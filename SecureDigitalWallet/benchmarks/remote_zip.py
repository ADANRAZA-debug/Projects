import io
from urllib.request import Request, urlopen


class RemoteZip(io.RawIOBase):
    """Read the ZIP directory and selected entries through HTTP range requests."""

    def __init__(self, url):
        self.url = url
        self.position = 0
        with urlopen(Request(url, headers={"Range": "bytes=0-0"}), timeout=30) as response:
            if response.status != 206:
                raise RuntimeError("Dataset host must support ZIP range requests.")
            self.size = int(response.headers["Content-Range"].split("/")[-1])

    def seekable(self):
        return True

    def tell(self):
        return self.position

    def seek(self, offset, whence=0):
        self.position = (0, self.position, self.size)[whence] + offset
        return self.position

    def read(self, length=-1):
        stop = self.size if length < 0 else min(self.position + length, self.size)
        if stop <= self.position:
            return b""
        request = Request(
            f"{self.url}?zip_range={self.position}-{stop}",
            headers={"Range": f"bytes={self.position}-{stop - 1}"},
        )
        with urlopen(request, timeout=60) as response:
            expected = f"bytes {self.position}-{stop - 1}/{self.size}"
            if response.status != 206 or response.headers.get("Content-Range") != expected:
                raise RuntimeError("Dataset host returned a different range.")
            data = response.read()
        if len(data) != stop - self.position:
            raise RuntimeError("Truncated ZIP data.")
        self.position = stop
        return data
