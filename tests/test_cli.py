import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest

CLI = Path(__file__).resolve().parents[1] / 'gltf_core_package_check.py'


class PackageTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.doc = {"asset": {"version": "2.0"}}

    def write(self, path, b):
        p = self.root / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b)
        return p

    def run_doc(self, *flags, asset='main.gltf', bin_chunk=None):
        source = json.dumps(self.doc).encode()
        if asset.endswith('.glb'):
            source += b' ' * (-len(source) % 4)
            body = struct.pack('<I4s', len(source), b'JSON') + source
            if bin_chunk is not None:
                body += struct.pack('<I4s', len(bin_chunk), b'BIN\x00') + bin_chunk
            source = struct.pack('<4sII',b'glTF',2,len(body)+12) + body
        p = subprocess.run([sys.executable,str(CLI),str(self.write(asset, source)),*map(str, flags)],
                           capture_output=True, text=True)
        return p.returncode, json.loads(p.stdout) if p.stdout else None

    def test_staged_and_single_file(self):
        self.doc.update(buffers=[{"uri":"model.bin","byteLength":5}], images=[{"uri":"img.png"}])
        self.write('model.bin',b'12345')
        self.write('img.png',b'not decoded')
        code, report = self.run_doc()
        self.assertEqual((code,report['external_local_references']),(0,2))
        self.assertEqual(self.run_doc('--single-file')[0],1)

    def test_bin_cannot_hide_missing_image(self):
        self.doc.update(buffers=[{"byteLength":4}],images=[{"uri":"missing.png"}])
        code,r=self.run_doc(asset='main.glb',bin_chunk=b'1234')
        self.assertEqual((code,r['images'][0]['storage']),(1,'missing_local'))

    def test_glb_buffer_view_image(self):
        self.doc.update(buffers=[{"byteLength":3}],bufferViews=[{"buffer":0,"byteLength":3}],images=[{"bufferView":0}])
        code,r=self.run_doc('--single-file',asset='main.glb',bin_chunk=b'123\x00')
        self.assertEqual((code,r['images'][0]['via_buffer']),(0,0))

    def test_glb_label_without_bin(self):
        self.doc['buffers']=[{"byteLength":4}]
        self.assertEqual(self.run_doc(asset='main.glb')[1]['buffers'][0]['storage'],'no_core_storage')

    def test_image_view_beyond_buffer_fails(self):
        self.doc.update(buffers=[{"byteLength":4}],bufferViews=[{"buffer":0,"byteOffset":1,"byteLength":4}],images=[{"bufferView":0}])
        self.assertEqual(self.run_doc(asset='main.glb',bin_chunk=b'1234')[0],1)

    def test_relative_percent_uri_and_parent_inside_root(self):
        self.doc['images']=[{"uri":"../textures/Paint%20A.png"}]
        self.write('textures/Paint A.png',b'staged')
        self.assertEqual(self.run_doc('--root',self.root,asset='models/main.gltf')[0],0)

    def test_local_wrong_case(self):
        self.doc['images']=[{"uri":"paint.png"}]
        self.write('Paint.png',b'staged')
        self.assertEqual(self.run_doc()[1]['images'][0]['storage'],'case_mismatch')

    def test_short_buffer(self):
        self.doc['buffers']=[{"uri":"model.bin","byteLength":5}]
        self.write('model.bin',b'1234')
        code,r=self.run_doc()
        self.assertEqual((code,r['buffers'][0]['file_bytes']),(1,4))

    def test_data_metadata(self):
        self.doc['images']=[{"uri":"data:image/png;base64,AAAA"}]
        self.assertEqual(self.run_doc('--single-file')[0],0)

    def test_remote_never_fetched(self):
        self.doc['images']=[{"uri":"https://example.invalid/image.png"}]
        code,r=self.run_doc()
        self.assertEqual((code,r['images'][0]),(1,{"index":0,"ok":False,"storage":"nonlocal_uri"}))

    def test_required_extension_is_not_certified(self):
        self.doc['extensionsRequired']=['KHR_texture_basisu']
        self.assertEqual(self.run_doc()[0],1)

    def test_image_view_of_short_buffer(self):
        self.doc.update(buffers=[{"uri":"model.bin","byteLength":5}],bufferViews=[{"buffer":0,"byteLength":5}],images=[{"bufferView":0}])
        self.write('model.bin',b'1234')
        code,r=self.run_doc()
        self.assertEqual((code,r['images'][0]['ok']),(1,False))

    def test_outside_root(self):
        self.doc['images']=[{"uri":"../alternate.png"}]
        self.assertEqual(self.run_doc()[1]['images'][0]['storage'],'outside_release_root')
