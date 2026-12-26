"""Exercise HDR capability classification without touching a display or GPU."""
import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import linux_hdr_probe as hdr


def edid(*payloads):
    """Build synthetic EDID with checksummed CTA data blocks."""
    base = bytearray(128)
    base[:8] = b"\x00\xff\xff\xff\xff\xff\xff\x00"
    base[126] = len(payloads)
    blocks = [base]
    for payload in payloads:
        cta = bytearray(128)
        cta[:4] = bytes((2, 3, 4 + len(payload), 0))
        cta[4:4 + len(payload)] = payload
        blocks.append(cta)
    for block in blocks:
        block[-1] = -sum(block) & 255
    return b"".join(blocks)


def randr(data):
    props = "".join("\t\t" + data[i:i+16].hex() + "\n" for i in range(0, len(data), 16))
    return "HDMI-0 connected primary 3840x2160+0+0 (normal)\n\tEDID: \n" + props


class HdrProbe(unittest.TestCase):
    def test_multiple_cta_extensions(self):
        raw = edid(b"\xe3\x06\x04\x01", b"\xe3\x06\x08\x01")
        self.assertEqual(hdr.edid_capabilities(raw), {"edid": "valid", "pq": True, "hlg": True})
        self.assertFalse(hdr.edid_capabilities(edid())["pq"])

    def test_missing_damaged_and_truncated_hdr_are_unknown(self):
        raw = edid(b"\xe3\x06\x0c\x01")
        for data in (b"", raw[:128], raw[:-1] + b"\x01", edid(b"\xe3\x06\x0c"), edid(b"\xe2\x06\x08")):
            with self.subTest(size=len(data)):
                self.assertIsNone(hdr.edid_capabilities(data)["pq"])
                self.assertIsNone(hdr.edid_capabilities(data)["hlg"])

    def test_non_hdr_capability_overhang_does_not_enable_hdr(self):
        data = hdr.edid_capabilities(edid(b"\xe2\x00"))
        self.assertIn("truncated", data["edid"])
        self.assertFalse(data["pq"])
        self.assertFalse(data["hlg"])

    def test_randr_ignores_inactive_connectors(self):
        text = randr(edid(b"\xe3\x06\x04\x01")) + "DP-1 connected (normal)\nUSB-C disconnected\n"
        self.assertEqual(hdr.xrandr_outputs(text),
                         [dict(name="HDMI-0", mode="3840x2160", edid="valid", pq=True, hlg=False)])

    def test_high_precision_and_eotf_must_be_the_same_surface_format(self):
        formats = [hdr.SurfaceFormat(58, 0), hdr.SurfaceFormat(44, hdr.PQ), hdr.SurfaceFormat(97, hdr.HLG)]
        caps = hdr.surface_capabilities(formats)
        self.assertFalse(caps["pq"])
        self.assertTrue(caps["hlg"])

    def test_matching_capabilities_do_not_prove_active_hdr(self):
        vk = dict(swapchain_colorspace=True, devices=[dict(pq=True, hlg=False, swapchain=True)])
        replies = [randr(edid(b"\xe3\x06\x0c\x01")), "depth of root window: 30 planes", json.dumps(vk)]
        with patch.dict(os.environ, XDG_SESSION_TYPE="x11"), patch.object(hdr, "read", side_effect=replies):
            status = hdr.probe()
        self.assertTrue(status["native_hdr_candidate"])
        self.assertFalse(status["hlg_candidate"])
        self.assertIsNone(status["active_hdr"])
        self.assertIsNone(hdr.candidate(status["outputs"] * 2, vk, "pq"))
        vk["devices"].append(dict(pq=False, hlg=False, swapchain=True))
        self.assertIsNone(hdr.candidate(status["outputs"], vk, "pq"))

    def test_unavailable_probe_does_not_predict_output(self):
        with patch.dict(os.environ, XDG_SESSION_TYPE="x11"), patch.object(hdr, "read", return_value=None):
            status = hdr.probe()
        self.assertIsNone(status["native_hdr_candidate"])
        self.assertIsNone(status["active_hdr"])

    def test_wayland_protocol_alone_is_insufficient(self):
        with (patch.dict(os.environ, XDG_SESSION_TYPE="wayland"),
              patch.object(hdr, "read", return_value="interface: 'wp_color_manager_v1'"),
              patch.object(hdr, "drm_outputs", return_value=[dict(pq=True, hlg=True)])):
            status = hdr.probe()
        self.assertTrue(status["wp_color_manager_v1"])
        self.assertIsNone(status["native_hdr_candidate"])

    @patch.object(hdr, "read")
    def test_direct_file_requires_matching_transfer(self, read):
        display = dict(session="x11", native_hdr_candidate=True, pq_candidate=True, hlg_candidate=False)
        for transfer, expected in (("smpte2084,", True), ("arib-std-b67", False),
                                   ("bt709", False), ("unknown", False), (None, False)):
            with self.subTest(transfer=transfer):
                read.return_value = transfer
                self.assertEqual(hdr.can_request_native(display, Path(__file__)), expected)
        read.return_value = "arib-std-b67"
        self.assertTrue(hdr.can_request_native(dict(display, hlg_candidate=True), Path(__file__)))
        read.reset_mock()
        self.assertTrue(hdr.can_request_native(display, Path(__file__).parent))
        self.assertFalse(hdr.can_request_native(dict(display, native_hdr_candidate=False), Path(__file__)))
        read.assert_not_called()


if __name__ == "__main__":
    unittest.main()
