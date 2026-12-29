# tests/verify/test_shared_data.py
"""Amendment 1.4, item R5: finding where a paper says its data are shared."""
from table_check.verify.shared_data import find_shared_data


def test_repository_links_are_found_once_each_in_order():
    lines = ["Data Availability Statement", "The data are available at https://osf.io/ABCDE/ and in",
             "the Harvard Dataverse, doi:10.7910/DVN/ABC123. See also osf.io/abcde.",
             "Code: https://github.com/someone/replication-files."]
    out = find_shared_data(lines)
    assert [(l["kind"], l["ref"]) for l in out["links"]] == [
        ("osf", "abcde"), ("dataverse", "10.7910/dvn/abc123"), ("github", "someone/replication-files")]
    assert out["statement"].startswith("Data Availability Statement")


def test_a_link_broken_over_two_lines_is_joined():
    out = find_shared_data(["Files are deposited at https://doi.org/10.5281/zenodo.", "1234567 for reuse."])
    assert [(l["kind"], l["ref"]) for l in out["links"]] == [("zenodo", "1234567")]


def test_journal_supporting_files_and_other_repositories():
    lines = ["S1 Dataset. https://doi.org/10.1371/journal.pone.9999999.s001", "ICPSR doi 10.3886/ICPSR99999.v1",
             "figshare 10.6084/m9.figshare.987654.v2 and Mendeley 10.17632/abcd1234.1",
             "openicpsr.org/openicpsr/project/112233"]
    kinds = [l["kind"] for l in find_shared_data(lines)["links"]]
    assert kinds == ["plos_si", "icpsr", "figshare", "mendeley", "icpsr"]


def test_osf_preprints_and_a_sentence_end_are_not_links():
    out = find_shared_data(["See osf.io/preprints for more.", "We ended here.", "Next sentence."])
    assert out["links"] == [] and out["statement"] is None


def test_a_paper_with_no_statement():
    assert find_shared_data(["Nothing about data here."]) == {"links": [], "statement": None}


def test_a_plos_statement_pointing_to_supporting_information_lists_its_first_file():
    lines = ["Data Availability Statement: All relevant data are within the manuscript and its Supporting",
             "Information files."]
    out = find_shared_data(lines, doi="10.1371/journal.pone.9999999")
    assert out["links"] == [{"kind": "plos_si", "ref": "10.1371/journal.pone.9999999.s001", "line": None,
                             "derived": True}]
    assert find_shared_data(lines, doi="10.1007/s00000-000-1")["links"] == []
