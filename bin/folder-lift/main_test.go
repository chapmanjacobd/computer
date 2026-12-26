package main

import (
	"os"
	"path/filepath"
	"testing"
)

func TestCollapseLayers(t *testing.T) {
	tmpDir := t.TempDir()

	parent := filepath.Join(tmpDir, "src")
	target := filepath.Join(parent, "match_me")
	childDir := filepath.Join(target, "subfolder")

	if err := os.MkdirAll(childDir, 0o755); err != nil {
		t.Fatalf("failed to create setup dirs: %v", err)
	}

	file1 := filepath.Join(target, "file1.txt")
	file2 := filepath.Join(childDir, "file2.txt")

	if err := os.WriteFile(file1, []byte("data1"), 0o644); err != nil {
		t.Fatalf("failed to write file1: %v", err)
	}
	if err := os.WriteFile(file2, []byte("data2"), 0o644); err != nil {
		t.Fatalf("failed to write file2: %v", err)
	}

	args := MoveArgs{
		Root:    parent,
		Targets: map[string]bool{"match_me": true},
	}

	if err := collapseLayers(args); err != nil {
		t.Fatalf("collapseLayers failed: %v", err)
	}

	expectedFile1 := filepath.Join(parent, "file1.txt")
	expectedSubfolder := filepath.Join(parent, "subfolder")
	expectedFile2 := filepath.Join(expectedSubfolder, "file2.txt")

	if _, err := os.Stat(expectedFile1); os.IsNotExist(err) {
		t.Errorf("expected file1 to be lifted to %s, but it does not exist", expectedFile1)
	}

	if _, err := os.Stat(expectedFile2); os.IsNotExist(err) {
		t.Errorf("expected nested file2 to exist at %s, but it does not exist", expectedFile2)
	}

	if _, err := os.Stat(target); !os.IsNotExist(err) {
		t.Errorf("expected target directory %s to be deleted, but it still exists", target)
	}
}

func TestCollapseLayers_MultipleScenarios(t *testing.T) {
	tests := []struct {
		name       string
		targets    map[string]bool
		setupDirs  []string
		setupFiles []string
		wantExist  []string
		wantAbsent []string
	}{
		{
			name:    "Single layer matching folder is lifted",
			targets: map[string]bool{"drop": true},
			setupDirs: []string{
				"root/drop",
				"root/keep",
			},
			setupFiles: []string{
				"root/drop/a.txt",
				"root/keep/b.txt",
			},
			wantExist: []string{
				"root/a.txt",
				"root/keep/b.txt",
			},
			wantAbsent: []string{
				"root/drop",
			},
		},
		{
			name:    "Consecutive nested matching targets",
			targets: map[string]bool{"drop": true},
			setupDirs: []string{
				"root/drop",
				"root/drop/drop",
			},
			setupFiles: []string{
				"root/drop/drop/deep.txt",
			},
			wantExist: []string{
				"root/deep.txt",
			},
			wantAbsent: []string{
				"root/drop",
			},
		},
	}

	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			tmpDir := t.TempDir()

			for _, d := range tt.setupDirs {
				if err := os.MkdirAll(filepath.Join(tmpDir, d), 0o755); err != nil {
					t.Fatalf("failed to create dir %s: %v", d, err)
				}
			}
			for _, f := range tt.setupFiles {
				full := filepath.Join(tmpDir, f)
				if err := os.MkdirAll(filepath.Dir(full), 0o755); err != nil {
					t.Fatalf("failed to create parent dir for %s: %v", f, err)
				}
				if err := os.WriteFile(full, []byte("test"), 0o644); err != nil {
					t.Fatalf("failed to write %s: %v", f, err)
				}
			}

			args := MoveArgs{
				Root:    filepath.Join(tmpDir, "root"),
				Targets: tt.targets,
			}

			if err := collapseLayers(args); err != nil {
				t.Fatalf("collapseLayers failed: %v", err)
			}

			for _, path := range tt.wantExist {
				full := filepath.Join(tmpDir, path)
				if _, err := os.Stat(full); os.IsNotExist(err) {
					t.Errorf("expected path to exist: %s", path)
				}
			}

			for _, path := range tt.wantAbsent {
				full := filepath.Join(tmpDir, path)
				if _, err := os.Stat(full); !os.IsNotExist(err) {
					t.Errorf("expected path to be removed: %s", path)
				}
			}
		})
	}
}

func TestCollapseLayers_Conflicts(t *testing.T) {
	tests := []struct {
		name       string
		setupDirs  []string
		setupFiles map[string]string
		wantDirs   []string
		wantFiles  map[string]string
		wantAbsent []string
	}{
		{
			name:      "Different files preserve both",
			setupDirs: []string{"root/drop"},
			setupFiles: map[string]string{
				"root/a.txt":      "existing",
				"root/drop/a.txt": "lifted",
			},
			wantFiles: map[string]string{
				"root/a.txt":   "lifted",
				"root/a_1.txt": "existing",
			},
			wantAbsent: []string{"root/drop"},
		},
		{
			name:      "Identical files delete source copy",
			setupDirs: []string{"root/drop"},
			setupFiles: map[string]string{
				"root/a.txt":      "same",
				"root/drop/a.txt": "same",
			},
			wantFiles: map[string]string{
				"root/a.txt": "same",
			},
			wantAbsent: []string{"root/drop", "root/a_1.txt"},
		},
		{
			name:      "Folder over file renames file",
			setupDirs: []string{"root/drop/sub"},
			setupFiles: map[string]string{
				"root/sub":            "existing file",
				"root/drop/sub/x.txt": "nested",
			},
			wantDirs: []string{"root/sub"},
			wantFiles: map[string]string{
				"root/sub/x.txt": "nested",
				"root/sub_1":     "existing file",
			},
			wantAbsent: []string{"root/drop"},
		},
		{
			name:      "File over folder merges into folder",
			setupDirs: []string{"root/sub", "root/drop"},
			setupFiles: map[string]string{
				"root/sub/existing.txt": "existing",
				"root/drop/sub":         "lifted file",
			},
			wantDirs: []string{"root/sub"},
			wantFiles: map[string]string{
				"root/sub/existing.txt": "existing",
				"root/sub/sub":          "lifted file",
			},
			wantAbsent: []string{"root/drop"},
		},
	}

	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			tmpDir := t.TempDir()

			for _, d := range tt.setupDirs {
				if err := os.MkdirAll(filepath.Join(tmpDir, d), 0o755); err != nil {
					t.Fatalf("failed to create dir %s: %v", d, err)
				}
			}
			for f, content := range tt.setupFiles {
				full := filepath.Join(tmpDir, f)
				if err := os.MkdirAll(filepath.Dir(full), 0o755); err != nil {
					t.Fatalf("failed to create parent dir for %s: %v", f, err)
				}
				if err := os.WriteFile(full, []byte(content), 0o644); err != nil {
					t.Fatalf("failed to write %s: %v", f, err)
				}
			}

			err := collapseLayers(MoveArgs{
				Root:    filepath.Join(tmpDir, "root"),
				Targets: map[string]bool{"drop": true},
			})
			if err != nil {
				t.Fatalf("collapseLayers failed: %v", err)
			}

			for _, d := range tt.wantDirs {
				info, err := os.Stat(filepath.Join(tmpDir, d))
				if err != nil {
					t.Errorf("expected directory %s to exist: %v", d, err)
				} else if !info.IsDir() {
					t.Errorf("expected %s to be a directory", d)
				}
			}

			for f, want := range tt.wantFiles {
				got, err := os.ReadFile(filepath.Join(tmpDir, f))
				if err != nil {
					t.Errorf("expected file %s to exist: %v", f, err)
				} else if string(got) != want {
					t.Errorf("file %s content = %q, want %q", f, string(got), want)
				}
			}

			for _, p := range tt.wantAbsent {
				if _, err := os.Lstat(filepath.Join(tmpDir, p)); !os.IsNotExist(err) {
					t.Errorf("expected path %s to be absent", p)
				}
			}
		})
	}
}

func TestCollapseLayers_DedupeStopsAtRoot(t *testing.T) {
	tests := []struct {
		name       string
		root       string
		setupDirs  []string
		setupFiles map[string]string
		wantExist  []string
		wantAbsent []string
	}{
		{
			name: "Matching ancestor above root is ignored",
			root: "keep/root",
			setupDirs: []string{
				"keep/root/keep/sub",
			},
			setupFiles: map[string]string{
				"keep/root/keep/sub/file.txt": "data",
			},
			wantExist: []string{
				"keep/root/keep/sub/file.txt",
			},
			wantAbsent: []string{
				"keep/root/sub",
			},
		},
		{
			name: "Duplicate within root is collapsed",
			root: "root",
			setupDirs: []string{
				"root/keep/keep/sub",
			},
			setupFiles: map[string]string{
				"root/keep/keep/sub/file.txt": "data",
			},
			wantExist: []string{
				"root/keep/sub/file.txt",
			},
			wantAbsent: []string{
				"root/keep/keep",
			},
		},
		{
			name: "Duplicate matching root name is collapsed",
			root: "dup",
			setupDirs: []string{
				"dup/dup/keep",
			},
			setupFiles: map[string]string{
				"dup/dup/keep/file.txt": "data",
			},
			wantExist: []string{
				"dup/keep/file.txt",
			},
			wantAbsent: []string{
				"dup/dup",
			},
		},
	}

	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			tmpDir := t.TempDir()

			for _, d := range tt.setupDirs {
				if err := os.MkdirAll(filepath.Join(tmpDir, d), 0o755); err != nil {
					t.Fatalf("failed to create dir %s: %v", d, err)
				}
			}
			for f, content := range tt.setupFiles {
				full := filepath.Join(tmpDir, f)
				if err := os.MkdirAll(filepath.Dir(full), 0o755); err != nil {
					t.Fatalf("failed to create parent dir for %s: %v", f, err)
				}
				if err := os.WriteFile(full, []byte(content), 0o644); err != nil {
					t.Fatalf("failed to write %s: %v", f, err)
				}
			}

			err := collapseLayers(MoveArgs{
				Root:    filepath.Join(tmpDir, tt.root),
				Targets: map[string]bool{"unused": true},
				Dedupe:  true,
			})
			if err != nil {
				t.Fatalf("collapseLayers failed: %v", err)
			}

			for _, p := range tt.wantExist {
				if _, err := os.Stat(filepath.Join(tmpDir, p)); os.IsNotExist(err) {
					t.Errorf("expected path to exist: %s", p)
				}
			}

			for _, p := range tt.wantAbsent {
				if _, err := os.Lstat(filepath.Join(tmpDir, p)); !os.IsNotExist(err) {
					t.Errorf("expected path to be absent: %s", p)
				}
			}
		})
	}
}

func TestCollapseLayers_RequeuesDirectoryAfterMerge(t *testing.T) {
	tmpDir := t.TempDir()

	setupDirs := []string{
		"root/merge",
		"root/z/merge/drop",
	}
	for _, d := range setupDirs {
		if err := os.MkdirAll(filepath.Join(tmpDir, d), 0o755); err != nil {
			t.Fatalf("failed to create dir %s: %v", d, err)
		}
	}

	setupFiles := map[string]string{
		"root/merge/existing.txt":    "existing",
		"root/z/merge/drop/file.txt": "lifted",
	}
	for f, content := range setupFiles {
		if err := os.WriteFile(filepath.Join(tmpDir, f), []byte(content), 0o644); err != nil {
			t.Fatalf("failed to write %s: %v", f, err)
		}
	}

	err := collapseLayers(MoveArgs{
		Root: filepath.Join(tmpDir, "root"),
		Targets: map[string]bool{
			"z":    true,
			"drop": true,
		},
	})
	if err != nil {
		t.Fatalf("collapseLayers failed: %v", err)
	}

	wantFiles := map[string]string{
		"root/merge/existing.txt": "existing",
		"root/merge/file.txt":     "lifted",
	}
	for f, want := range wantFiles {
		got, err := os.ReadFile(filepath.Join(tmpDir, f))
		if err != nil {
			t.Errorf("expected file %s to exist: %v", f, err)
		} else if string(got) != want {
			t.Errorf("file %s content = %q, want %q", f, string(got), want)
		}
	}

	for _, p := range []string{"root/z", "root/merge/drop"} {
		if _, err := os.Lstat(filepath.Join(tmpDir, p)); !os.IsNotExist(err) {
			t.Errorf("expected path %s to be absent", p)
		}
	}
}

func TestCollapseLayers_PreservesEmptyDirsAndSymlinks(t *testing.T) {
	tmpDir := t.TempDir()

	root := filepath.Join(tmpDir, "root")
	target := filepath.Join(root, "drop")
	if err := os.MkdirAll(filepath.Join(target, "empty"), 0o755); err != nil {
		t.Fatalf("failed to create setup dirs: %v", err)
	}

	if err := os.WriteFile(filepath.Join(target, "file.txt"), []byte("data"), 0o644); err != nil {
		t.Fatalf("failed to write file: %v", err)
	}
	if err := os.Symlink("file.txt", filepath.Join(target, "link.txt")); err != nil {
		t.Fatalf("failed to create symlink: %v", err)
	}

	err := collapseLayers(MoveArgs{
		Root:    root,
		Targets: map[string]bool{"drop": true},
	})
	if err != nil {
		t.Fatalf("collapseLayers failed: %v", err)
	}

	info, err := os.Stat(filepath.Join(root, "empty"))
	if err != nil {
		t.Errorf("expected empty directory to be lifted: %v", err)
	} else if !info.IsDir() {
		t.Errorf("expected %s to be a directory", filepath.Join(root, "empty"))
	}

	link, err := os.Readlink(filepath.Join(root, "link.txt"))
	if err != nil {
		t.Errorf("expected symlink to be lifted: %v", err)
	} else if link != "file.txt" {
		t.Errorf("symlink target = %q, want %q", link, "file.txt")
	}

	if _, err := os.Lstat(target); !os.IsNotExist(err) {
		t.Errorf("expected target directory %s to be deleted, but it still exists", target)
	}
}

func TestCollapseLayers_ParentPrefixMatches(t *testing.T) {
	tmpDir := t.TempDir()

	parentPrefix := filepath.Join(tmpDir, "drop")
	root := filepath.Join(parentPrefix, "root")
	targetInside := filepath.Join(root, "drop")

	if err := os.MkdirAll(targetInside, 0o755); err != nil {
		t.Fatalf("failed to create setup dirs: %v", err)
	}

	file1 := filepath.Join(targetInside, "file1.txt")
	if err := os.WriteFile(file1, []byte("data1"), 0o644); err != nil {
		t.Fatalf("failed to write file1: %v", err)
	}

	args := MoveArgs{
		Root:    root,
		Targets: map[string]bool{"drop": true},
	}

	if err := collapseLayers(args); err != nil {
		t.Fatalf("collapseLayers failed: %v", err)
	}

	expectedFile1 := filepath.Join(root, "file1.txt")
	if _, err := os.Stat(expectedFile1); os.IsNotExist(err) {
		t.Errorf("expected file1 to be lifted to %s, but it does not exist", expectedFile1)
	}

	unexpectedFile1 := filepath.Join(parentPrefix, "file1.txt")
	if _, err := os.Stat(unexpectedFile1); err == nil {
		t.Errorf("file1 was lifted ABOVE the root into %s", unexpectedFile1)
	}
}

func TestCollapseLayers_RootMatchesTarget(t *testing.T) {
	tmpDir := t.TempDir()

	root := filepath.Join(tmpDir, "drop")
	if err := os.MkdirAll(root, 0o755); err != nil {
		t.Fatalf("failed to create setup dirs: %v", err)
	}

	file1 := filepath.Join(root, "file1.txt")
	if err := os.WriteFile(file1, []byte("data1"), 0o644); err != nil {
		t.Fatalf("failed to write file1: %v", err)
	}

	args := MoveArgs{
		Root:    root,
		Targets: map[string]bool{"drop": true},
	}

	if err := collapseLayers(args); err != nil {
		t.Fatalf("collapseLayers failed: %v", err)
	}

	if _, err := os.Stat(root); os.IsNotExist(err) {
		t.Errorf("expected root directory %s to not be removed, but it was", root)
	}

	if _, err := os.Stat(file1); os.IsNotExist(err) {
		t.Errorf("expected file1 to remain at %s, but it was moved", file1)
	}
}

func TestCollapseLayers_DotRoot(t *testing.T) {
	t.Chdir(t.TempDir())

	targetDir := "drop"
	if err := os.MkdirAll(targetDir, 0o755); err != nil {
		t.Fatalf("failed to create setup dirs: %v", err)
	}

	file1 := filepath.Join(targetDir, "file1.txt")
	if err := os.WriteFile(file1, []byte("data1"), 0o644); err != nil {
		t.Fatalf("failed to write file1: %v", err)
	}

	args := MoveArgs{
		Root:    ".",
		Targets: map[string]bool{"drop": true},
	}

	if err := collapseLayers(args); err != nil {
		t.Fatalf("collapseLayers failed: %v", err)
	}

	expectedFile1 := "file1.txt"
	if _, err := os.Stat(expectedFile1); os.IsNotExist(err) {
		t.Errorf("expected file1 to be lifted to %s, but it does not exist", expectedFile1)
	}

	if _, err := os.Stat(targetDir); !os.IsNotExist(err) {
		t.Errorf("expected target directory %s to be deleted, but it still exists", targetDir)
	}
}
