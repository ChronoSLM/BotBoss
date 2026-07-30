from pathlib import Path
from devboss.tools_engine import read_file_tool, list_dir_tool, write_file_tool, run_bash_tool, execute_tool

def test_read_file_tool(tmp_path):
    test_file = tmp_path / "test.txt"
    test_file.write_text("hello world")
    
    res = read_file_tool({"path": "test.txt"}, tmp_path)
    assert res == "hello world"
    
    res_err = read_file_tool({"path": "missing.txt"}, tmp_path)
    assert "Error" in res_err

def test_write_file_tool(tmp_path):
    res = write_file_tool({"path": "new.txt", "content": "hello there"}, tmp_path)
    assert "Successfully" in res
    assert (tmp_path / "new.txt").read_text() == "hello there"

def test_list_dir_tool(tmp_path):
    (tmp_path / "a.txt").write_text("")
    (tmp_path / "b.txt").write_text("")
    
    res = list_dir_tool({"path": "."}, tmp_path)
    assert "a.txt" in res
    assert "b.txt" in res

def test_run_bash_tool(tmp_path):
    chunks = []
    def on_chunk(chunk):
        chunks.append(chunk)
        
    res = run_bash_tool({"command": "echo works"}, tmp_path, on_output_chunk=on_chunk)
    # Output could have carriage returns on Windows
    assert "works" in res
    assert any("works" in c for c in chunks)

def test_execute_tool(tmp_path):
    (tmp_path / "test.txt").write_text("magic")
    res = execute_tool("read_file", {"path": "test.txt"}, tmp_path)
    assert res == "magic"
    
    res_err = execute_tool("invalid_tool", {}, tmp_path)
    assert "Error: Unknown tool" in res_err
