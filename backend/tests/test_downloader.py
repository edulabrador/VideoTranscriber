import io
import json
import tempfile
import threading
import unittest
from http.client import HTTPResponse
from pathlib import Path
from unittest.mock import Mock, patch

from backend.core.downloader import _download_with_cobalt
from backend.core.errors import DownloadError


class FakeResponse:
    def __init__(self, body: bytes, headers: dict[str, str] | None = None):
        self.stream = io.BytesIO(body)
        self.headers = headers or {}

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return None

    def read(self, size: int = -1) -> bytes:
        return self.stream.read(size)


class CobaltDownloaderTests(unittest.TestCase):
    def test_truncated_response_is_rejected_and_partial_file_removed(self):
        api = FakeResponse(b'{"status":"tunnel","url":"https://example.invalid/file.mp4"}')
        socket = Mock()
        socket.makefile.return_value = io.BytesIO(
            b"HTTP/1.1 200 OK\r\nContent-Length: 128\r\n\r\n" + b"x" * 37
        )
        response = HTTPResponse(socket)
        response.begin()
        with tempfile.TemporaryDirectory() as directory, patch(
            "backend.core.downloader.urlopen", side_effect=[api, response]
        ):
            with self.assertRaisesRegex(DownloadError, "incompleta"):
                _download_with_cobalt(
                    "https://x.com/creator/status/123", Path(directory), "http://127.0.0.1:9187",
                    threading.Event(), None,
                )
            self.assertEqual(list(Path(directory).iterdir()), [])

    def test_stream_without_content_length_is_allowed(self):
        api = FakeResponse(b'{"status":"tunnel","url":"https://example.invalid/file.mp4"}')
        with tempfile.TemporaryDirectory() as directory, patch(
            "backend.core.downloader.urlopen", side_effect=[api, FakeResponse(b"audio")]
        ):
            result = _download_with_cobalt(
                "https://x.com/creator/status/123", Path(directory), "http://127.0.0.1:9187",
                threading.Event(), None,
            )
            self.assertEqual(result.audio_path.read_bytes(), b"audio")

    def test_downloads_tunnel_response_to_temporary_directory(self):
        api_body = json.dumps(
            {
                "status": "tunnel",
                "url": "http://127.0.0.1:9000/tunnel?id=test",
                "filename": "tiktok_creator_123.mp4",
            }
        ).encode()
        media = b"fake-video"

        with tempfile.TemporaryDirectory() as directory:
            with patch(
                "backend.core.downloader.urlopen",
                side_effect=[
                    FakeResponse(api_body),
                    FakeResponse(media, {"Content-Length": str(len(media))}),
                ],
            ) as mocked_urlopen:
                result = _download_with_cobalt(
                    "https://www.tiktok.com/@creator/video/123",
                    Path(directory),
                    "http://127.0.0.1:9000",
                    threading.Event(),
                    None,
                    "compact",
                )

            self.assertEqual(result.audio_path.read_bytes(), media)
            self.assertEqual(result.title, "tiktok_creator_123")
            request_payload = json.loads(mocked_urlopen.call_args_list[0].args[0].data)
            self.assertEqual(request_payload["downloadMode"], "audio")
            self.assertEqual(request_payload["audioFormat"], "best")
            self.assertEqual(request_payload["audioBitrate"], "64")


if __name__ == "__main__":
    unittest.main()
