import gzip
import unittest
import zlib

from contextcanary import unpack as unpack_module
from contextcanary.unpack import has_brotli, has_zstd, unpack

TEXT = b'{"context": "CC-CLP-HM1E9RA5F2KH copied text"}'


def layers_by_name(body, **kwargs):
    return dict(unpack(body, **kwargs))


class UnpackTests(unittest.TestCase):
    def test_raw_body_is_always_first(self):
        self.assertEqual(unpack(TEXT), [("raw", TEXT)])

    def test_gzip(self):
        self.assertEqual(layers_by_name(gzip.compress(TEXT))["gzip"], TEXT)

    def test_zlib(self):
        self.assertEqual(layers_by_name(zlib.compress(TEXT))["zlib"], TEXT)

    def test_raw_deflate_needs_the_header_hint(self):
        compressor = zlib.compressobj(wbits=-15)
        body = compressor.compress(TEXT) + compressor.flush()
        self.assertNotIn("deflate", layers_by_name(body))
        self.assertEqual(layers_by_name(body, content_encoding="deflate")["deflate"], TEXT)

    def test_gzip_inside_gzip(self):
        body = gzip.compress(gzip.compress(TEXT))
        self.assertEqual(layers_by_name(body)["gzip+gzip"], TEXT)

    def test_gzip_header_alone_is_skipped_not_an_error(self):
        body = gzip.compress(TEXT)[:10]
        self.assertEqual([name for name, _ in unpack(body)], ["raw"])

    def test_cut_off_gzip_still_gives_what_it_can(self):
        body = gzip.compress(TEXT * 50)
        out = layers_by_name(body[: len(body) - 8])["gzip"]  # drop the gzip trailer
        self.assertTrue(TEXT in out)

    def test_not_compressed_at_all(self):
        self.assertEqual(unpack(b"\x1f\x8b but not really gzip"), [("raw", b"\x1f\x8b but not really gzip")])

    def test_output_is_capped(self):
        bomb = gzip.compress(b"\0" * 1_000_000)  # about 1 KB that unpacks to 1 MB
        out = layers_by_name(bomb, max_output=1000)["gzip"]
        self.assertEqual(len(out), 1000)

    @unittest.skipUnless(has_zstd(), "no zstd library installed")
    def test_zstd(self):
        if unpack_module._std_zstd is not None:
            body = unpack_module._std_zstd.compress(TEXT)
        else:
            body = unpack_module._zstandard.ZstdCompressor().compress(TEXT)
        self.assertEqual(layers_by_name(body)["zstd"], TEXT)

    @unittest.skipUnless(has_brotli(), "brotli is not installed")
    def test_brotli_needs_the_header_hint(self):
        body = unpack_module._brotli.compress(TEXT)
        self.assertNotIn("br", layers_by_name(body))
        self.assertEqual(layers_by_name(body, content_encoding="gzip, br")["br"], TEXT)


if __name__ == "__main__":
    unittest.main()
