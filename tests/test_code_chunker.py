from app.code_chunker import MAX_CHARS, chunk_file


def chunk(tmp_path, source):
    path = tmp_path / "sample.py"
    path.write_text(source, encoding="utf-8")
    return chunk_file(path, tmp_path)


def test_function_chunk_includes_decorator(tmp_path):
    source = "import functools\n\n@functools.cache\ndef add(a, b):\n    return a + b\n"
    [result] = chunk(tmp_path, source)
    assert (result["symbol"], result["kind"]) == ("add", "function")
    assert (result["start_line"], result["end_line"]) == (3, 5)


def test_class_is_split_into_header_and_methods(tmp_path):
    source = "class Greeter:\n    name = 'x'\n\n    def hello(self):\n        return self.name\n"
    header, method = chunk(tmp_path, source)
    assert (header["symbol"], header["start_line"], header["end_line"]) == ("Greeter", 1, 3)
    assert (method["symbol"], method["kind"]) == ("Greeter.hello", "method")
    assert (method["start_line"], method["end_line"]) == (4, 5)


def test_long_function_is_split_without_losing_lines(tmp_path):
    source = "def big():\n" + "".join(f"    value_{i} = {i}\n" for i in range(400))
    parts = chunk(tmp_path, source)
    assert len(parts) > 1
    assert all(len(p["code"]) <= MAX_CHARS for p in parts)
    assert "\n".join(p["code"] for p in parts) == source.rstrip("\n")
    assert all(b["start_line"] == a["end_line"] + 1 for a, b in zip(parts, parts[1:]))


def test_file_with_syntax_error_is_skipped(tmp_path):
    assert chunk(tmp_path, "def broken(:\n") == []
