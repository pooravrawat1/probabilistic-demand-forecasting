from __future__ import annotations

from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[1]
MARKDOWN = sorted([ROOT / "README.md", ROOT / "AGENTS.md", *(ROOT / "docs").glob("*.md")])
LINK = re.compile(r"!?\[[^\]]*\]\(([^)\s]+)\)")
HEADING = re.compile(r"^#+\s+(.*)$", re.MULTILINE)
INCLUDE = re.compile(r"\\includegraphics(?:\[[^\]]*\])?\{([^}]+)\}")
GRAPHICS_PATH = re.compile(r"\\graphicspath\{\{([^}]+)\}\}")


def _anchors(text: str) -> set[str]:
    anchors = set()
    for heading in HEADING.findall(text):
        slug = re.sub(r"[^\w\- ]", "", heading.strip().lower()).replace(" ", "-")
        anchors.add(slug)
    return anchors


class DocumentationLinkTest(unittest.TestCase):
    def test_relative_links_and_anchors_resolve(self) -> None:
        broken = []
        for path in MARKDOWN:
            text = path.read_text(encoding="utf-8")
            for target in LINK.findall(text):
                if target.startswith(("http://", "https://", "mailto:")):
                    continue
                file_part, _, anchor = target.partition("#")
                linked = (path.parent / file_part).resolve() if file_part else path
                if not linked.exists():
                    broken.append(f"{path.name}: {target}")
                elif anchor and linked.suffix == ".md":
                    if anchor not in _anchors(linked.read_text(encoding="utf-8")):
                        broken.append(f"{path.name}: {target}")
        self.assertEqual(broken, [])

    def test_report_and_slide_figures_exist(self) -> None:
        missing = []
        for source in (ROOT / "report" / "report.tex", ROOT / "slides" / "slides.tex"):
            text = source.read_text(encoding="utf-8")
            base = source.parent / GRAPHICS_PATH.search(text).group(1)
            for name in INCLUDE.findall(text):
                if not (base / name).is_file():
                    missing.append(f"{source.name}: {name}")
        self.assertEqual(missing, [])

    def test_report_citations_are_defined(self) -> None:
        text = (ROOT / "report" / "report.tex").read_text(encoding="utf-8")
        cited = {
            key.strip()
            for group in re.findall(r"\\cite\{([^}]+)\}", text)
            for key in group.split(",")
        }
        defined = set(re.findall(r"\\bibitem\{([^}]+)\}", text))
        self.assertEqual(cited - defined, set())
        self.assertEqual(defined - cited, set())


if __name__ == "__main__":
    unittest.main()
