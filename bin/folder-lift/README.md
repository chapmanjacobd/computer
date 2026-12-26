# folder-lift

A Go CLI utility that traverses a directory breadth-first and collapses matched parent folders by moving their contents up one level.

## Installation

```bash
go build -o folder-lift .

```

## Usage

```bash
folder-lift [--dedupe] <root-folder-path> <target-folder-names...>
```

- `<root-folder-path>` is scanned recursively; the root folder itself is never collapsed.
- `<target-folder-names...>` lists folder names to collapse by moving their contents up one level. At least one name is required.
- `--dedupe` also collapses folders whose name matches an ancestor folder within the scan root.

### Example

Given this initial structure:

```text
src/
└── app/
    └── match_me/
        ├── config.json
        └── assets/
            └── logo.png

```

Running the command:

```bash
folder-lift ./src match_me

```

Transforms the structure to:

```text
src/
└── app/
    ├── config.json
    └── assets/
        └── logo.png

```

## Name Conflicts

Lifted entries are merged with existing entries in the parent folder instead of skipping collisions:

- Identical files are deduplicated.
- Differing files are both kept; the existing destination file is renamed to a unique name.
- File-versus-folder conflicts are merged, keeping both entries.

## Output Format

The tool prints all file and folder movements as they occur:

```text
src/app/match_me/config.json
--> src/app/config.json

src/app/match_me/assets
--> src/app/assets

```

## Testing

Run the test suite using:

```bash
go test -v ./...
```
