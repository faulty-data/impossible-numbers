"""A small invented lead for the tests. No real paper, DOI or person."""
from html import escape


def lead(**changes) -> dict:
    """A fully valid lead; keyword arguments replace top-level keys."""
    d = {
        "schema": 1,
        "id": "example-lead-1",
        "paper": {"doi": "10.9999/example.1", "pmcid": "PMC1234567", "licence": "CC BY", "year": 2020,
                  "journal": "Journal of Examples", "citations": 4, "countries": ["US"], "registered_trial": False},
        "kind": "impossible-as-printed",
        "source_scan": "example-scan",
        "claims": [{
            "where": {"section": "Table 2", "row": "Outcome A", "column": "p", "pdf_page": 3},
            "quotes": ["AOR 1.19; 95% CI 0.84–1.69", "p = .016"],
            "rule": "ratio-interval-p",
            "inputs": {"ratio": {"value": 1.19, "quote": 0}, "p": {"value": 0.016, "quote": 1}},
        }],
        "main_claim": {"where": "abstract", "quote": "Outcome A was significantly higher"},
        "status": {"sources": {"result": "agree", "at": "2026-12-21T10:00:00+00:00", "by": "code"}},
    }
    d.update(changes)
    return d


def pdf_bytes(*pages, media=(0, 0, 612, 792), crop=None, rotate=0) -> bytes:
    """A small PDF written by hand. Each page is a list of (x, y, text) or (x, y, text, size) in Helvetica; x and y
    are the PDF coordinates of the baseline, from the bottom left. Text is Latin-1 plus the true minus sign."""
    def literal(text):
        # Codes 0o320 and 0o267 are the minus sign (by the /Differences below) and the middle dot.
        out = text.replace("\\", r"\\").replace("(", r"\(").replace(")", r"\)")
        return out.replace("\u2212", r"\320").encode("latin-1")

    def box(values):
        return b"[%d %d %d %d]" % values

    kids = b" ".join(b"%d 0 R" % (4 + 2 * i) for i in range(len(pages)))
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>",
               b"<< /Type /Pages /Kids [%s] /Count %d >>" % (kids, len(pages)),
               b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica "
               b"/Encoding << /BaseEncoding /WinAnsiEncoding /Differences [208 /minus] >> >>"]
    for i, lines in enumerate(pages):
        stream = b"\n".join(b"BT /F1 %d Tf %d %d Td (%s) Tj ET"
                            % ((line[3] if len(line) > 3 else 10), line[0], line[1], literal(line[2]))
                            for line in lines)
        extra = b"/CropBox " + box(crop) if crop else b""
        objects.append(b"<< /Type /Page /Parent 2 0 R /MediaBox %s %s /Rotate %d /Resources "
                       b"<< /Font << /F1 3 0 R >> >> /Contents %d 0 R >>" % (box(media), extra, rotate, 5 + 2 * i))
        objects.append(b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream))
    out, offsets = b"%PDF-1.4\n", []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (number, body)
    start = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    return out + b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, start)


def jats(*tables) -> str:
    """An article whose body holds these table-wraps."""
    return f"<article><front/><body><sec>{''.join(tables)}</sec></body></article>"


def wrap(header, rows, caption="Group and outcome", foot="") -> str:
    """A table-wrap with one header row. Cells are plain text; a cell or a header that starts with "<" is markup."""
    def cells(texts, tag):
        return "<tr>" + "".join(x if x.startswith("<t") else f"<{tag}>{x if x.startswith('<') else escape(x)}</{tag}>"
                                for x in texts) + "</tr>"

    head = header if isinstance(header, str) else cells(header, "th")
    return (f"<table-wrap><label>Table 2</label><caption><p>{escape(caption)}</p></caption><table><thead>{head}</thead>"
            f"<tbody>{''.join(cells(r, 'td') for r in rows)}</tbody></table>"
            f"<table-wrap-foot><p>{escape(foot)}</p></table-wrap-foot></table-wrap>")


def crude_claim(counts, estimate, low=None, high=None, heading="COR (95% CI)") -> tuple:
    """(inputs, quotes, xml) of ratio-against-counts, all numbers given as they are printed: the heading, the row and
    the reference row are one quote each, and the table prints them."""
    a, b, c, d = map(str, counts)
    cell = estimate if low is None else f"{estimate} ({low}, {high})"
    texts = {"a": (a, 1), "b": (b, 1), "c": (c, 2), "d": (d, 2), "estimate": (estimate, 1)}
    if low is not None:
        texts.update(low=(low, 1), high=(high, 1))
    inputs = {k: {"value": float(v) if "." in v else int(v.replace(",", "")), "quote": q} for k, (v, q) in texts.items()}
    rows = [("Group one", a, b, cell), ("Group two", c, d, "1")]
    xml = jats(wrap(("Characteristic", "Ill", "Well", heading), rows))
    return inputs, [heading, *(" ".join(r) for r in rows)], xml


# A lead that has passed every step, as the code steps leave it.
PASSING = {"sources": "agree", "recompute": "stands: 1 of 1 claims; cannot tell: 0",
           "innocent": "none found for 1 of 1 standing claims; blocked: 0", "notices": "none found",
           "main_claim": "linked", "reread": "agrees", "owner_page_check": "as printed"}


def status(**results) -> dict:
    steps = dict(PASSING, **results)
    return {step: {"result": result, "at": "2026-12-21T09:30:00+00:00",
                   "by": "owner" if step == "owner_page_check" else "code"} for step, result in steps.items()}


def found(innocent="clean", **changes) -> dict:
    """One entry of claim_results."""
    return {"recompute": "cannot tell" if innocent == "not tried" else "stands", "why": "An invented reason.",
            "innocent": innocent, "blocking": ["the interval is at 99%"] if innocent == "blocked" else [],
            "would_fit_if": [], "not_tried_by_code": [], **changes}


def complete(**changes) -> dict:
    from lead_tools.schema import claims_checksum
    d = lead(status=status(), claim_results=[found()])
    d["paper"]["doi"] = "10.0000/example.1"
    d.update(changes)
    if "claim_results" in d:
        d.setdefault("claims_sha256", claims_checksum(d["claims"]))
    return d
