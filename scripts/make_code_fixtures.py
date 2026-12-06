"""Writes the code the template generator produces for a few prompts into frontend/src/sandbox/fixtures/,
so the browser tests run the REAL generated code. A backend test fails if these files are out of date.
  python scripts/make_code_fixtures.py          (rewrite)
  python scripts/make_code_fixtures.py --check  (exit 1 if out of date)"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from loomform.codegen import templates  # noqa: E402
from loomform.codegen.backends import CodeInput, TemplateCodeBackend  # noqa: E402

PROMPTS = {"crate": "a wooden crate", "lamp": "a tall floor lamp", "barrel": "an old barrel", "table": "a small table",
           "mug": "a blue mug", "vase": "a ceramic vase"}


def generate() -> dict[str, str]:
    be, out = TemplateCodeBackend(), {}
    for name, prompt in PROMPTS.items():
        spec = be.make_spec(CodeInput(prompt, None))
        snippets: dict[str, list[str]] = {}
        for p in templates.ORDER:
            snippets[p] = be.write_pass(spec, p, snippets)
        out[f"{name}.js"] = templates.assemble(spec, snippets, backend="template/1")
    return out


def main() -> int:
    folder = ROOT / "frontend/src/sandbox/fixtures"
    files = generate()
    if "--check" in sys.argv:
        stale = [n for n, c in files.items() if not (folder / n).exists() or (folder / n).read_text() != c]
        print("fixtures are up to date" if not stale else f"out of date: {stale}")
        return 1 if stale else 0
    folder.mkdir(parents=True, exist_ok=True)
    for n, c in files.items():
        (folder / n).write_text(c)
    print(f"wrote {len(files)} fixtures")
    return 0


if __name__ == "__main__":
    sys.exit(main())
