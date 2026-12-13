"""Validate OpenAPI + embedded examples and strict quote coordinates."""

from pathlib import Path
import yaml
from jsonschema import Draft202012Validator, FormatChecker
from openapi_spec_validator import validate

ROOT = Path(__file__).resolve().parents[2]


def main():
    n = 0
    for name in ("openapi.yaml", "report.openapi.yaml"):
        spec = yaml.safe_load((ROOT / "api" / name).read_text())
        validate(spec)

        def resolve(value):
            if isinstance(value, dict) and "$ref" in value:
                current = spec
                for part in value["$ref"].split("/")[1:]:
                    current = current[part]
                return current
            return value

        def walk(node):
            nonlocal n
            if isinstance(node, dict):
                if "schema" in node:
                    validator = Draft202012Validator(
                        {**node["schema"], "components": spec["components"]},
                        format_checker=FormatChecker(),
                    )
                    values = []
                    if "example" in node:
                        values.append(node["example"])
                    for example in node.get("examples", {}).values():
                        values.append(resolve(example)["value"])
                    for value in values:
                        validator.validate(value)
                        n += 1
                for value in node.values():
                    walk(value)
            elif isinstance(node, list):
                for value in node:
                    walk(value)

        walk(spec["paths"])
        if name == "openapi.yaml":
            examples = spec["components"]["examples"]
            request = examples["BatchRequest"]["value"]
            response = examples["BatchResponse"]["value"]
            assert request["batch_id"] == response["batch_id"]
            for inp, out in zip(request["reviews"], response["results"], strict=True):
                for key in ("platform", "review_id", "product_id"):
                    assert inp[key] == out[key]
                for problem in out["problems"]:
                    for ev in problem["evidence"]:
                        assert inp["text"][ev["start"] : ev["end"]] == ev["text"]
    print(f"OpenAPI: 2 valid documents; {n} examples; example quote offsets valid")


if __name__ == "__main__":
    main()
