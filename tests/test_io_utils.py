"""共享写入工具：LF 统一与父目录创建。"""
from io_utils import write_text_lf


def test_write_text_lf_preserves_lf(tmp_path):
    path = tmp_path / "nested" / "demo.md"
    write_text_lf(path, "a\nb\n")

    assert path.read_bytes() == b"a\nb\n"
    assert path.exists()
