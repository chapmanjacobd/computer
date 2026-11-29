package main

import (
	"encoding/json"
	"math"
	"strings"
	"sync"
	"testing"

	"github.com/twpayne/go-geos"
)

const (
	squarePolygon = `{"type": "Polygon", "coordinates": [[[0, 0], [0, 10], [10, 10], [10, 0], [0, 0]]]}`

	// The centroid of this U-shaped polygon is at x=4.08, which falls in the
	// notch and is therefore outside the polygon.
	uShapePolygon = `{"type": "Polygon", "coordinates": [[[0, 0], [0, 10], [10, 10], [10, 8], [2, 8], [2, 2], [10, 2], [10, 0], [0, 0]]]}`
)

func TestFormatCoord(t *testing.T) {
	tests := []struct {
		name string
		in   float64
		want string
	}{
		{name: "integer", in: 10, want: "10"},
		{name: "zero", in: 0, want: "0"},
		{name: "five decimals", in: 1.23456, want: "1.23456"},
		{name: "trailing zeros trimmed", in: 1.5, want: "1.5"},
		{name: "whole number with decimals trimmed", in: 10.0, want: "10"},
		{name: "negative value", in: -1.23456, want: "-1.23456"},
		{name: "rounds up at the fifth decimal", in: 1.234567, want: "1.23457"},
		{name: "rounds down at the fifth decimal", in: 1.234564, want: "1.23456"},
		{name: "negative rounds away from zero", in: -1.234567, want: "-1.23457"},
	}

	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			if got := formatCoord(tt.in); got != tt.want {
				t.Errorf("formatCoord(%v) = %q, want %q", tt.in, got, tt.want)
			}
		})
	}
}

func TestIsNullJSON(t *testing.T) {
	tests := []struct {
		name string
		in   json.RawMessage
		want bool
	}{
		{name: "empty", in: json.RawMessage(""), want: true},
		{name: "null", in: json.RawMessage("null"), want: true},
		{name: "whitespace only", in: json.RawMessage("  \n\t"), want: false},
		{name: "object", in: json.RawMessage(`{"type":"Point"}`), want: false},
		{name: "array", in: json.RawMessage(`[1,2]`), want: false},
	}

	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			if got := isNullJSON(tt.in); got != tt.want {
				t.Errorf("isNullJSON(%q) = %v, want %v", tt.in, got, tt.want)
			}
		})
	}
}

func TestSafeGeom(t *testing.T) {
	ctx := geos.NewContext()
	point := ctx.NewPoint([]float64{1, 2})

	tests := []struct {
		name    string
		f       func() *geos.Geom
		wantNil bool
		wantErr bool
	}{
		{
			name: "normal return",
			f:    func() *geos.Geom { return point },
		},
		{
			name:    "nil result",
			f:       func() *geos.Geom { return nil },
			wantNil: true,
		},
		{
			name:    "recovered panic",
			f:       func() *geos.Geom { panic("boom") },
			wantNil: true,
			wantErr: true,
		},
	}

	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			got, err := safeGeom(tt.f)
			if (got == nil) != tt.wantNil {
				t.Errorf("safeGeom() geometry nil = %v, want %v", got == nil, tt.wantNil)
			}
			if (err != nil) != tt.wantErr {
				t.Errorf("safeGeom() error = %v, want error %v", err, tt.wantErr)
			}
			if tt.wantErr && err != nil && !strings.Contains(err.Error(), "geos panic") {
				t.Errorf("safeGeom() error = %q, want a geos panic error", err)
			}
		})
	}
}

func TestSafeBool(t *testing.T) {
	tests := []struct {
		name    string
		f       func() bool
		want    bool
		wantErr bool
	}{
		{
			name: "returns true",
			f:    func() bool { return true },
			want: true,
		},
		{
			name: "returns false",
			f:    func() bool { return false },
		},
		{
			name:    "recovered panic",
			f:       func() bool { panic("boom") },
			wantErr: true,
		},
	}

	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			got, err := safeBool(tt.f)
			if got != tt.want {
				t.Errorf("safeBool() = %v, want %v", got, tt.want)
			}
			if (err != nil) != tt.wantErr {
				t.Errorf("safeBool() error = %v, want error %v", err, tt.wantErr)
			}
			if tt.wantErr && err != nil && !strings.Contains(err.Error(), "geos panic") {
				t.Errorf("safeBool() error = %q, want a geos panic error", err)
			}
		})
	}
}

func checkCoords(t *testing.T, name string, g *geos.Geom, wantX, wantY float64) {
	t.Helper()

	if g == nil {
		t.Errorf("%s: got nil geometry", name)
		return
	}
	if g.IsEmpty() {
		t.Errorf("%s: got empty geometry", name)
		return
	}
	if math.Abs(g.X()-wantX) > 1e-9 || math.Abs(g.Y()-wantY) > 1e-9 {
		t.Errorf("%s: got (%v, %v), want (%v, %v)", name, g.X(), g.Y(), wantX, wantY)
	}
}

func TestRepresentativePoint(t *testing.T) {
	ctx := geos.NewContext()

	tests := []struct {
		name         string
		geojson      string
		expectIsPt   bool
		expectedType geos.TypeID
		wantEmpty    bool
		hasCoords    bool
		wantX        float64
		wantY        float64
		check        func(t *testing.T, source, point *geos.Geom)
	}{
		{
			name:         "Point returns the same geometry",
			geojson:      `{"type": "Point", "coordinates": [10, 20]}`,
			expectIsPt:   true,
			expectedType: geos.TypeIDPoint,
			hasCoords:    true,
			wantX:        10,
			wantY:        20,
			check: func(t *testing.T, source, point *geos.Geom) {
				if source != point {
					t.Error("Point should be returned unchanged")
				}
			},
		},
		{
			name:         "LineString midpoint",
			geojson:      `{"type": "LineString", "coordinates": [[0, 0], [10, 0]]}`,
			expectedType: geos.TypeIDPoint,
			hasCoords:    true,
			wantX:        5,
			wantY:        0,
		},
		{
			name:         "MultiLineString chooses the longest component",
			geojson:      `{"type": "MultiLineString", "coordinates": [[[0, 0], [10, 0]], [[0, 10], [5, 10]]]}`,
			expectedType: geos.TypeIDPoint,
			hasCoords:    true,
			wantX:        5,
			wantY:        0,
		},
		{
			name:         "empty MultiLineString falls back to an empty point",
			geojson:      `{"type": "MultiLineString", "coordinates": []}`,
			expectedType: geos.TypeIDPoint,
			wantEmpty:    true,
		},
		{
			name:         "Polygon centroid is inside",
			geojson:      squarePolygon,
			expectedType: geos.TypeIDPoint,
			hasCoords:    true,
			wantX:        5,
			wantY:        5,
			check: func(t *testing.T, source, point *geos.Geom) {
				if !source.Intersects(point) {
					t.Error("centroid of a square should intersect the polygon")
				}
			},
		},
		{
			name:         "U-shaped polygon centroid outside falls back to a point on the surface",
			geojson:      uShapePolygon,
			expectedType: geos.TypeIDPoint,
			check: func(t *testing.T, source, point *geos.Geom) {
				centroid := source.Centroid()
				if source.Intersects(centroid) {
					t.Error("test setup is wrong: the U-shape centroid should be outside")
					return
				}
				if !source.Intersects(point) {
					t.Error("fallback point should be on the polygon surface")
				}
			},
		},
		{
			name:         "GeometryCollection falls back to a point on the surface",
			geojson:      `{"type": "GeometryCollection", "geometries": [{"type": "Point", "coordinates": [10, 20]}]}`,
			expectedType: geos.TypeIDPoint,
			hasCoords:    true,
			wantX:        10,
			wantY:        20,
		},
	}

	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			g, err := ctx.NewGeomFromGeoJSON(tt.geojson)
			if err != nil {
				t.Fatalf("failed to parse geojson: %v", err)
			}

			pt, isPt, err := representativePoint(g, 1)
			if err != nil {
				t.Fatalf("representativePoint returned error: %v", err)
			}
			if pt == nil {
				t.Fatal("representativePoint returned nil geometry")
			}

			if pt.TypeID() != tt.expectedType {
				t.Errorf("expected type %v, got %v", tt.expectedType, pt.TypeID())
			}
			if isPt != tt.expectIsPt {
				t.Errorf("expected isPoint=%v, got %v", tt.expectIsPt, isPt)
			}
			if tt.wantEmpty {
				if !pt.IsEmpty() {
					t.Error("expected an empty fallback point")
				}
			} else if tt.hasCoords {
				checkCoords(t, tt.name, pt, tt.wantX, tt.wantY)
			}
			if tt.check != nil {
				tt.check(t, g, pt)
			}
		})
	}
}

func TestMidpointOfLongestLine(t *testing.T) {
	ctx := geos.NewContext()

	tests := []struct {
		name    string
		geojson string
		wantX   float64
		wantY   float64
		wantErr string
	}{
		{
			name:    "single line",
			geojson: `{"type": "MultiLineString", "coordinates": [[[0, 0], [10, 0]]]}`,
			wantX:   5,
			wantY:   0,
		},
		{
			name:    "multiple lines chooses the longest",
			geojson: `{"type": "MultiLineString", "coordinates": [[[0, 0], [10, 0]], [[0, 10], [5, 10]]]}`,
			wantX:   5,
			wantY:   0,
		},
		{
			name:    "longest line can be later in the list",
			geojson: `{"type": "MultiLineString", "coordinates": [[[0, 0], [2, 0]], [[0, 5], [10, 5]]]}`,
			wantX:   5,
			wantY:   5,
		},
		{
			name:    "zero lines returns an error",
			geojson: `{"type": "MultiLineString", "coordinates": []}`,
			wantErr: "empty MultiLineString",
		},
	}

	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			g, err := ctx.NewGeomFromGeoJSON(tt.geojson)
			if err != nil {
				t.Fatalf("failed to parse geojson: %v", err)
			}

			pt, err := midpointOfLongestLine(g)
			if tt.wantErr != "" {
				if err == nil {
					t.Fatalf("expected an error containing %q, got none", tt.wantErr)
				}
				if !strings.Contains(err.Error(), tt.wantErr) {
					t.Errorf("error = %q, want it to contain %q", err, tt.wantErr)
				}
				if pt != nil {
					t.Errorf("expected nil point on error, got %v", pt)
				}
				return
			}
			if err != nil {
				t.Fatalf("midpointOfLongestLine returned error: %v", err)
			}
			checkCoords(t, tt.name, pt, tt.wantX, tt.wantY)
		})
	}
}

func TestWorker(t *testing.T) {
	tests := []struct {
		name       string
		raw        string
		wantNoGeom bool
		wantErr    bool
		wantOut    string
	}{
		{
			name:    "valid point passes through unchanged",
			raw:     `{"type":"Feature","geometry":{"type":"Point","coordinates":[10,20]}}`,
			wantOut: `{"type":"Feature","geometry":{"type":"Point","coordinates":[10,20]}}`,
		},
		{
			name:    "valid polygon is replaced with its centroid",
			raw:     `{"type":"Feature","geometry":{"type":"Polygon","coordinates":[[[0,0],[0,10],[10,10],[10,0],[0,0]]]}}`,
			wantOut: `{"geometry":{"type":"Point","coordinates":[5,5]},"type":"Feature"}`,
		},
		{
			name:       "null geometry is skipped without an error",
			raw:        `{"type":"Feature","geometry":null}`,
			wantNoGeom: true,
		},
		{
			name:    "malformed JSON is skipped with an error",
			raw:     `{"type":"Feature"`,
			wantErr: true,
		},
		{
			name:    "invalid geometry is skipped with an error",
			raw:     `{"type":"Feature","geometry":{"type":"Nope","coordinates":[0,0]}}`,
			wantErr: true,
		},
	}

	jobs := make(chan Job, len(tests))
	results := make(chan Result, len(tests))
	for i, tt := range tests {
		jobs <- Job{LineNum: int64(i + 1), Raw: []byte(tt.raw)}
	}
	close(jobs)

	var wg sync.WaitGroup
	wg.Add(1)
	worker(jobs, results, &wg)
	close(results)

	got := make(map[int64]Result, len(tests))
	for res := range results {
		got[res.LineNum] = res
	}

	if len(got) != len(tests) {
		t.Fatalf("worker returned %d results, want %d", len(got), len(tests))
	}

	for i, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			res, ok := got[int64(i+1)]
			if !ok {
				t.Fatalf("worker returned no result for line %d", i+1)
			}

			if res.LineNum != int64(i+1) {
				t.Errorf("LineNum = %d, want %d", res.LineNum, i+1)
			}
			if res.SkippedNoGeom != tt.wantNoGeom {
				t.Errorf("SkippedNoGeom = %v, want %v", res.SkippedNoGeom, tt.wantNoGeom)
			}
			if res.SkippedErr != tt.wantErr {
				t.Errorf("SkippedErr = %v, want %v", res.SkippedErr, tt.wantErr)
			}
			if string(res.OutBytes) != tt.wantOut {
				t.Errorf("OutBytes = %q, want %q", res.OutBytes, tt.wantOut)
			}
		})
	}
}
