from backend.services.artifact_identity import sha256_utf8_lf


def test_text_hash_is_stable_across_line_endings(tmp_path):
    variants = (b"alpha\nbeta\n", b"alpha\r\nbeta\r\n", b"alpha\rbeta\r")
    hashes = []
    for index, content in enumerate(variants):
        path = tmp_path / f"variant-{index}.txt"
        path.write_bytes(content)
        hashes.append(sha256_utf8_lf(path))

    assert len(set(hashes)) == 1
