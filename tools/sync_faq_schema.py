"""sync_faq_schema.py — copy the homepage FAQ into its structured data (JSON-LD).

Google and AI answer engines read the FAQPage block at the top of
frontend/home.html. After you add or change a question in the FAQ section,
run this once so both say exactly the same thing:

    python tools/sync_faq_schema.py

It only rewrites the FAQPage part; everything else stays as it is.
"""
import html
import json
import re
import sys
from pathlib import Path

HOME = Path(__file__).resolve().parent.parent / "frontend" / "home.html"


def text_of(fragment):
    """HTML → plain text (links and <strong> become their words)."""
    fragment = re.sub(r"<br\s*/?>", " ", fragment)
    fragment = re.sub(r"</p>\s*<p[^>]*>", " ", fragment)
    fragment = re.sub(r"<[^>]+>", "", fragment)
    return re.sub(r"\s+", " ", html.unescape(fragment)).strip()


def faq_items(page):
    items = []
    for block in re.findall(r"<details>(.*?)</details>", page, re.S):
        q = re.search(r"<summary>(.*?)<svg", block, re.S)
        a = re.search(r'<div class="faq-a">(.*?)</div>\s*$', block, re.S)
        if not q or not a:
            continue
        # leave out the download fingerprint box (it is filled in live)
        answer = re.sub(r'<p class="apk-hash.*?</p>', "", a.group(1), flags=re.S)
        items.append({"@type": "Question", "name": text_of(q.group(1)),
                      "acceptedAnswer": {"@type": "Answer", "text": text_of(answer)}})
    return items


def main():
    page = HOME.read_text(encoding="utf-8")
    m = re.search(r'(<script type="application/ld\+json">)(.*?)(</script>)', page, re.S)
    if not m:
        print("No JSON-LD block found in home.html")
        return 1
    data = json.loads(m.group(2))
    items = faq_items(page)
    for node in data["@graph"]:
        if node.get("@type") == "FAQPage":
            node["mainEntity"] = items
    block = m.group(1) + "\n" + json.dumps(data, indent=1, ensure_ascii=False) + "\n  " + m.group(3)
    HOME.write_text(page[:m.start()] + block + page[m.end():], encoding="utf-8")
    print(f"FAQ structured data updated: {len(items)} questions.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
