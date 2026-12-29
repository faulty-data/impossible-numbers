# tests/corpus/test_licence.py
from dataclasses import replace
import pytest
from table_check.corpus.licence import FINDINGS, licence_finding, licences_in_text, pdf_text
from table_check.synth.generate import generate_suite
from table_check.synth.render import find_chrome, render_files
CASES = [
    ("Open Access This article is licensed under a Creative Commons Attribution 4.0 International License", {"cc-by"}),
    ("licensed under CC BY-NC-ND 4.0 (https://creativecommons.org/licenses/by-nc-nd/4.0/)", {"cc-by-nc-nd"}),
    ("Creative Commons Attribution-NonCommercial 4.0 License", {"cc-by-nc"}),
    ("Creative Commons Attribution-Non-\nCommercial-NoDerivs License", {"cc-by-nc-nd"}),
    ("http://creativecommons.org/licenses/by-sa/3.0/", {"cc-by-sa"}),
    ("https://creativecommons.org/publicdomain/zero/1.0/", {"public-domain"}),
    ("creativecommons.org/licenses/by/4.0/ and elsewhere CC BY-NC 4.0", {"cc-by", "cc-by-nc"}),
    ("© 2015 Elsevier Ltd. All rights reserved.", set()),
    ("http://creativecommons.org/licen\nses/by/4.0/", {"cc-by"}),
    ("Creative Commons Attribution-ShareAlike 4.0", {"cc-by-sa"}),
    ("CC0 1.0 Universal", {"public-domain"}),
    ("Creative Commons Attribution-NonCommercial-ShareAlike 4.0 International", {"cc-by-nc-sa"}),
    ("Creative Commons Attribution-NoDerivatives 4.0", {"cc-by-nd"}),
    ("ACC BY-law; cc by hand", set()),
    ("CC-BY 4.0", {"cc-by"}),
    ("Creative Commons Attribution\u2013NonCommercial 4.0", {"cc-by-nc"}),
    ("Creative Commons Attribution\u2011NonCommercial 4.0", {"cc-by-nc"}),
    ("Creative Commons Attribution\u00adNonCommercial 4.0", {"cc-by-nc"}),
    ("Creative Commons Attribution\u2212NonCommercial 4.0", {"cc-by-nc"}),
    ("Creative Commons\u00a0Attribution-NonCommercial 4.0", {"cc-by-nc"}),
    ("CC BY\u2013NC\u2013ND 4.0", {"cc-by-nc-nd"}),
    ("CC BY NC ND 4.0", {"cc-by-nc-nd"}),
    ("CC BY - NC - ND 4.0", {"cc-by-nc-nd"}),
    ("CC BY ND 4.0", {"cc-by-nd"}),
    ("CC BY SA 4.0", {"cc-by-sa"}),
    ("CC BY-\nNC-ND 4.0", {"cc-by-nc-nd"}),
    ("Creative Commons Attribution-NonCommercial\u2013NoDerivatives 4.0", {"cc-by-nc-nd"}),
    ("Creative Commons Attribution-NonCommercial-\nShareAlike 4.0", {"cc-by-nc-sa"}),
    ("creativecommons.org/licenses/by\u2011nc\u2011nd/4.0/", {"cc-by-nc-nd"}),
    ("Creative Commons Attribution 4.0 licence", {"cc-by"}),
]
UNREAD = [
    "Creative Commons Attribution NC-ND 4.0",
    "CC BY-NC-SA-ND 4.0",
    "Creative Commons Attribution-NonCommercial-SA 4.0",
    "Creative Commons Attribution-NoDerivs-NonCommercial 4.0",
    "Creative Commons Attribution - NC 4.0",
    "Creative Commons Attribution-NonCommercial-ShareAlike-NoDerivs",
]
@pytest.mark.parametrize("text, codes", CASES)
def test_licences_in_text(text, codes):
    assert licences_in_text(text) == frozenset(codes)
@pytest.mark.parametrize("text", UNREAD)
def test_a_partly_read_licence_never_confirms(text):
    codes = licences_in_text(text)
    assert codes
    assert licence_finding("cc-by", codes) == "pdf_differs"
    assert licence_finding("cc-by-nc", codes) == "pdf_differs"
def test_finding():
    assert licence_finding("cc-by", frozenset({"cc-by"})) == "confirmed"
    assert licence_finding("cc-by", frozenset()) == "pdf_silent"
    assert licence_finding("cc-by", frozenset({"cc-by-nc"})) == "pdf_differs"
    assert licence_finding("cc-by", frozenset({"cc-by", "cc-by-nc"})) == "pdf_differs"
    assert FINDINGS == ("confirmed", "pdf_silent", "pdf_differs", "pdf_unreadable")
def _ready():
    try:
        import pdfplumber  # noqa: F401
    except ImportError:
        return False
    return find_chrome() is not None
@pytest.mark.skipif(not _ready(), reason="renderer not installed")
def test_licence_read_from_a_rendered_pdf(tmp_path):
    st = generate_suite(seed=7, n_tables=1)[0]
    line = "This article is licensed under a Creative Commons Attribution-NonCommercial 4.0 International License."
    st = replace(st, table=replace(st.table, notes=replace(st.table.notes, quote=line)))
    out = render_files(st, tmp_path)
    assert licences_in_text(pdf_text(out["pdf"].read_bytes())) == frozenset({"cc-by-nc"})
NC_WORDINGS = [                                       # from the final review: none may confirm cc-by
    "licensed under a Creative Commons Attribution, NonCommercial licence",
    "Creative Commons Attribution License (http://creativecommons.org/licenses/by-nc)",
    "Creative Commons Attribution 4.0 NonCommercial",
    "Creative Commons Attribution Non​Commercial",
    "Creative Commons Attribution Non⁠Commercial",
    "Creative Commons Attribution Non﻿Commercial",
    "Creative Commons Attribution (CC BY 4.0 NC)",
    "Creative Commons Attribution; non-commercial use only",
    "cc by-nc 4.0 and Creative Commons Attribution",
    "Creative Commons Attribution 4.0. Reuse for non commercial purposes only.",
    "CC BY 4.0, ND",
]
@pytest.mark.parametrize("text", NC_WORDINGS)
def test_a_non_commercial_wording_never_confirms_cc_by(text):
    codes = licences_in_text(text)
    assert codes and licence_finding("cc-by", codes) == "pdf_differs"
@pytest.mark.parametrize("text, codes", [
    ("Creative Commons Attribution Non​Commercial 4.0", {"cc-by-nc"}),
    ("creativecommons.org/licenses/by-nc)", {"cc-by-nc"}),
    ("creativecommons.org/licenses/by-nc-nd.", {"cc-by-nc-nd"}),
    ("cc by-nc 4.0", {"cc-by-nc"}),
    ("cc-by 4.0", {"cc-by"}),
    ("cc by hand", set()),
    ("ACC BY-law", set()),
    ("Reuse for non-commercial purposes is allowed.", {"unread-variant"}),
    ("Creative Commons Attribution 4.0 International License", {"cc-by"}),
])
def test_more_wordings(text, codes):
    assert licences_in_text(text) == frozenset(codes)


BMC = ("This article is distributed under the terms of the Creative Commons Attribution 4.0 International License "
       "(http://creativecommons.org/licenses/by/4.0/), which permits unrestricted use, distribution, and reproduction "
       "in any medium, provided you give appropriate credit to the original author(s) and the source, provide a link to "
       "the Creative Commons license, and indicate if changes were made. The Creative Commons Public Domain Dedication "
       "waiver (http://creativecommons.org/publicdomain/zero/1.0/) applies to the data made available in this article, "
       "unless otherwise stated.")
def test_a_cc0_waiver_for_the_data_is_not_the_articles_licence():
    assert licences_in_text(BMC) == frozenset({"cc-by"})
    assert licence_finding("cc-by", licences_in_text(BMC)) == "confirmed"
    broken = BMC.replace("publicdomain/zero/1.0/) applies", "publicdomain/zero/1.0/)\napplies").replace("waiver (", "waiver\n(")
    assert licences_in_text(broken) == frozenset({"cc-by"})
def test_cc0_for_the_article_still_reads_public_domain():
    text = ("This is an open access article distributed under the terms of the Creative Commons CC0 public domain "
            "dedication (https://creativecommons.org/publicdomain/zero/1.0/).")
    assert licences_in_text(text) == frozenset({"public-domain"})
    assert licences_in_text("Data are available under CC0. " + text) == frozenset({"public-domain"})


@pytest.mark.parametrize("text, expected", [
    ("The article is licensed under CC BY-NC 4.0 and the CC0 waiver applies to the data.", "cc-by-nc"),
    ("Licensed under the Creative Commons Attribution-NonCommercial License; the Creative Commons Public Domain "
     "Dedication waiver (http://creativecommons.org/publicdomain/zero/1.0/) applies to the data in this article.", "cc-by-nc"),
    ("Text is available under http://creativecommons.org/licenses/by-nc/4.0/ while CC0 applies to the data.", "cc-by-nc"),
    ("Licensed CC BY-NC-ND. http://creativecommons.org/licenses/by-nc-nd/4.0/ The CC0 waiver applies to the data.",
     "cc-by-nc-nd"),
    ("The CC0 Public Domain Dedication applies to the data made available in this article and to the article itself.",
     "public-domain"),
    ("This work is released under CC0 and the waiver applies to this article and its data.", "public-domain"),
])
def test_a_data_waiver_hides_no_other_term(text, expected):
    codes = licences_in_text(text)
    assert expected in codes
    assert codes != frozenset({"cc-by"})
    assert licence_finding("cc-by", codes) not in {"confirmed", "pdf_silent"}
def test_a_no_derivatives_term_beside_a_data_waiver_is_not_confirmed():
    text = ("The Creative Commons Attribution-NoDerivatives licence governs the article, whereas the CC0 dedication "
            "applies to the data.")
    assert licence_finding("cc-by", licences_in_text(text)) not in {"confirmed", "pdf_silent"}
