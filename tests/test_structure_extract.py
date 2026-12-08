"""structure_extract 的最小结构构建回归。"""
import structure_extract as se


def _data():
    return {
        "source": {
            "slug": "demo",
            "page_range": {"print": "1–4", "pdf": "11–14"},
        },
        "atoms": [{
            "atom_id": "demo__a1",
            "title": "示例原子",
            "owner_page": "demo",
            "source_loc": {"page": "PDF p.12"},
        }],
        "formulas": [], "tables": [], "figures": [],
    }


def _toc():
    return {
        "print_range": "1–4",
        "print_offset": 10,
        "chapters": [{
            "id": "ch1",
            "title": "第一章",
            "print_start": 1,
            "sections": [{
                "id": "sec1",
                "title": "第一节",
                "print_start": 1,
            }],
        }],
    }


def test_build_structure_places_block_on_pdf_page():
    structure, errors, blocks = se.build_structure(_toc(), _data())

    assert errors == []
    assert structure["range"] == {"print": [1, 4], "pdf": [11, 14]}
    assert structure["page_count"] == 4
    assert structure["stats"]["blocks"] == 1
    assert structure["pages"][1]["block_ids"] == ["demo__a1"]
    assert blocks["demo__a1"]["owner"] == "demo"


def test_build_structure_preserves_unplaced_block():
    data = _data()
    data["atoms"][0]["source_loc"] = {"page": "p.1"}
    structure, errors, _ = se.build_structure(_toc(), data)

    assert errors == []
    assert structure["stats"]["unplaced_blocks"] == 1
    assert structure["pages"][0]["block_ids"] == []


def test_validate_structure_accepts_minimal_fixture():
    data = _data()
    structure, _, _ = se.build_structure(_toc(), data)
    issues = se.validate_structure(data, structure)
    assert issues == []
