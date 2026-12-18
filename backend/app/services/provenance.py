from hashlib import file_digest, sha256


def fingerprint(frames):
    """Digest ordered file contents without storing observer paths."""
    digest = sha256()
    seen = set()
    for frame in frames:
        with open(frame.file_path, "rb") as stream:
            value = file_digest(stream, "sha256").digest()
        if value in seen:
            raise ValueError("Duplicate input file in detection sequence")
        seen.add(value)
        digest.update(value)
    return digest.hexdigest()
