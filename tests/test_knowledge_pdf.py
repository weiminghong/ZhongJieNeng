"""Offline PDF recognition fails closed; no downloaded OCR assets in tests."""
import json,unittest
from types import SimpleNamespace
from unittest.mock import patch
from cecep_console.knowledge_pdf import extract

class OfflinePDFTests(unittest.TestCase):
    def reader(self):return SimpleNamespace(pages=[SimpleNamespace(extract_text=lambda:'已有文字'),SimpleNamespace(extract_text=lambda:'')])
    def test_native_and_scanned_pages_keep_original_numbers(self):
        output=[dict(page=2,text='已有原件第二页的识别结果',method='ocr',confidence=.95)]
        with patch('cecep_console.knowledge_pdf.Path.is_file',return_value=True),patch('cecep_console.knowledge_pdf.subprocess.run',return_value=SimpleNamespace(returncode=0,stdout=json.dumps(output))):
            pages=extract(b'%PDF-existing',self.reader())
        self.assertEqual([p['page'] for p in pages],[1,2]);self.assertEqual(pages[0]['method'],'native_text');self.assertEqual(pages[1]['method'],'ocr')
    def test_wrong_page_and_unavailable_worker_preserve_missing(self):
        with patch('cecep_console.knowledge_pdf.Path.is_file',return_value=True),patch('cecep_console.knowledge_pdf.subprocess.run',return_value=SimpleNamespace(returncode=0,stdout=json.dumps([dict(page=3,text='wrong',method='ocr',confidence=.99)]))):
            self.assertEqual(extract(b'%PDF-existing',self.reader())[1]['method'],'unrecognized')
        with patch('cecep_console.knowledge_pdf.Path.is_file',return_value=False):
            self.assertEqual(extract(b'%PDF-existing',self.reader())[1]['text'],'')
