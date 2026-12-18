def test_requires_token(mock_http):
    assert mock_http.get("/ai/data/branches").status_code == 401


def test_paging_covers_all_rows(client):
    rows = client.fetch("sales-lines", branch_id="3")
    assert len(rows) == len({r["line_id"] for r in rows}) > 0
    assert all(r["branch_id"] == "3" for r in rows)


def test_capabilities(client):
    caps = client.capabilities()
    assert "bom" in caps.available and caps.labour_account_codes == ["6100", "6110"]
