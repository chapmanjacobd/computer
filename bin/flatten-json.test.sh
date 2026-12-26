#!/bin/sh -eu
# 0BSD (BSD Zero Clause)
# shellcheck enable=

cd "$(dirname "$0")"

got=$(mktemp sorted.XXXXXX)
trap 'rm "$got"' EXIT


indent () {
	python3 -m json.tool --indent 2
}

init () {
	./flatten-json "$@" | indent > "$got"
}

check () {
	indent | diff -u - "$got"
}

# flatten
init < flatten-json.fixtures/example-normal.json
check < flatten-json.fixtures/example-flat.json

# --expand
init --expand < flatten-json.fixtures/example-flat.json
check < flatten-json.fixtures/example-normal.json

# --separator, flatten
# XXX unfortunately there are slashes in json value so a basic sed isn't enough
init --separator : < flatten-json.fixtures/example-normal.json
sed -e s@/@:@g -e "s@<:@</@" < flatten-json.fixtures/example-flat.json | check

# --separator, --expand
sed -e s@/@:@g -e "s@<:@</@" < flatten-json.fixtures/example-normal.json | init --expand --separator :
check < flatten-json.fixtures/example-normal.json

# --indent
init --indent < flatten-json.fixtures/example-normal.json
cat < flatten-json.fixtures/example-flat.json | diff -u - "$got"

# --no-lists
init --expand --no-lists < flatten-json.fixtures/example-flat.json
check < flatten-json.fixtures/example-normal-no-lists.json 

