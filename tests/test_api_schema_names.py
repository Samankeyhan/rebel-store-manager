"""Two response models with the same class name in different modules get module-qualified names in the OpenAPI schema,
which silently renames the generated frontend type (lib/api-types.ts) the screens import. Every schema class name is unique."""

import collections
import glob
import re


def test_every_api_schema_class_name_is_unique():
    names = collections.defaultdict(list)
    for path in glob.glob("api/schemas/*.py"):
        with open(path, encoding="utf-8") as handle:
            for match in re.finditer(r"^class (\w+)\(", handle.read(), re.M):
                names[match.group(1)].append(path)
    assert {name: files for name, files in names.items() if len(files) > 1} == {}
