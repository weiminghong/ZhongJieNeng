"""OOXML fixtures are software test data; they are not project evidence."""
import copy
import hashlib
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from cecep_console.energy_document_extraction import extract_original, as_knowledge, NS
from cecep_console import knowledge_core as core
from cecep_console.energy_knowledge import import_project_documents, reindex_project_documents, retrieve
from cecep_console.energy_store import opened, encoded, ident
from cecep_console.storage import Store


def package(parts):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as z:
        for key, value in parts.items():
            z.writestr(key, value)
    return out.getvalue()


def docx(body, extra=None):
    declarations = " ".join('xmlns:' + k + '="' + v + '"' for k, v in NS.items())
    return package({"word/document.xml": '<w:document ' + declarations + '><w:body>' + body + '</w:body></w:document>', **(extra or {})})


def paragraph(text):
    return '<w:p><w:r><w:t>' + text + '</w:t></w:r></w:p>'


def mathrun(text):
    return '<m:r><m:t>' + text + '</m:t></m:r>'


def formula():
    absolute = '<m:d><m:dPr><m:begChr m:val="|"/><m:endChr m:val="|"/></m:dPr><m:e>' + mathrun('P−') + '<m:acc><m:e>' + mathrun('P') + '</m:e></m:acc></m:e></m:d>'
    total = '<m:nary><m:naryPr><m:chr m:val="∑"/></m:naryPr><m:sub>' + mathrun('t=1') + '</m:sub><m:sup>' + mathrun('N') + '</m:sup><m:e>' + absolute + '</m:e></m:nary>'
    return '<m:oMath>' + mathrun('ACC=1−') + '<m:f><m:num>' + total + '</m:num><m:den>' + mathrun('Rbase') + '</m:den></m:f></m:oMath>'


def drawing():
    return '<w:p><w:r><w:drawing><wp:inline><wp:docPr id="4" name="原图" descr="图题不是图内文字"/><a:graphic><a:graphicData><a:blip r:embed="rId1"/></a:graphicData></a:graphic></wp:inline></w:drawing></w:r></w:p>'


def pictured():
    rels = '<Relationships xmlns="' + NS['pr'] + '"><Relationship Id="rId1" Target="media/image1.png" Type="' + NS['r'] + '/image"/></Relationships>'
    return docx(paragraph('前文') + drawing() + paragraph('图1 预测过程'), {'word/_rels/document.xml.rels': rels, 'word/media/image1.png': b'synthetic-pixel-fixture'})


def slides(padding=0):
    declarations = " ".join('xmlns:' + k + '="' + v + '"' for k, v in NS.items())
    sp = '<p:sp><p:nvSpPr><p:cNvPr id="5" name="标题"/></p:nvSpPr><p:txBody><a:p><a:r><a:t>先展示第二部件</a:t></a:r></a:p></p:txBody></p:sp>'
    pic = '<p:pic><p:nvPicPr><p:cNvPr id="8" name="图8"/></p:nvPicPr><p:blipFill><a:blip r:embed="image"/></p:blipFill></p:pic>'
    tbl = '<p:graphicFrame><p:nvGraphicFramePr><p:cNvPr id="9" name="表格"/></p:nvGraphicFramePr><a:graphic><a:graphicData><a:tbl><a:tr><a:tc><a:txBody><a:p><a:r><a:t>表头</a:t></a:r></a:p></a:txBody></a:tc></a:tr><a:tr><a:tc><a:txBody><a:p><a:r><a:t>单元格</a:t></a:r></a:p></a:txBody></a:tc></a:tr></a:tbl></a:graphicData></a:graphic></p:graphicFrame>'
    presentation = '<p:presentation ' + declarations + '><p:sldIdLst><p:sldId id="2" r:id="two"/><p:sldId id="1" r:id="one"/></p:sldIdLst></p:presentation>'
    rels = '<Relationships xmlns="' + NS['pr'] + '"><Relationship Id="two" Target="slides/slide2.xml" Type="' + NS['r'] + '/slide"/><Relationship Id="one" Target="slides/slide1.xml" Type="' + NS['r'] + '/slide"/></Relationships>'
    parts = {'ppt/presentation.xml': presentation, 'ppt/_rels/presentation.xml.rels': rels,
             'ppt/slides/slide2.xml': '<p:sld ' + declarations + '><p:cSld><p:spTree>' + sp + pic + tbl + '</p:spTree></p:cSld></p:sld>',
             'ppt/slides/slide1.xml': '<p:sld ' + declarations + '><p:cSld><p:spTree>' + sp.replace('先展示第二部件', '后展示第一部件') + '</p:spTree></p:cSld></p:sld>',
             'ppt/slides/_rels/slide2.xml.rels': '<Relationships xmlns="' + NS['pr'] + '"><Relationship Id="image" Target="../media/image1.png" Type="' + NS['r'] + '/image"/></Relationships>',
             'ppt/media/image1.png': b'pixel-fixture'}
    if padding:
        # Stored random-looking bytes exercise the real original size gate.
        parts['ppt/media/padding.bin'] = os.urandom(padding)
    return package(parts)


class DocumentExtractionTests(unittest.TestCase):
    def test_math_preserves_denominator_absolute_hat_sum_and_raw_locator(self):
        result = extract_original('test.docx', docx('<w:p>' + formula() + '</w:p>'))
        text = result['clauses'][0]['text']
        for value in (r'\frac{', r'}{Rbase}', r'\left|', r'\right|', r'\hat{P}', r'\sum_{t=1}^{N}'):
            self.assertIn(value, text)
        self.assertEqual(result['coverage']['formulas_complete'], 1)
        record = result['formulas'][0]
        self.assertIn('oMath', record['xml'])
        self.assertIn('w:p[1]/m:oMath[1]', record['locator'])
        self.assertEqual(record['xml_sha256'], hashlib.sha256(record['xml'].encode()).hexdigest())
        self.assertNotIn('xml', result['clauses'][0]['anchor']['formulas'][0])
        self.assertEqual(as_knowledge(result)[1], 'ready')

    def test_root_subscripts_superscripts_and_hidden_degree(self):
        xml = '<m:oMath><m:rad><m:radPr><m:degHide m:val="1"/></m:radPr><m:deg>' + mathrun('discarded-degree') + '</m:deg><m:e><m:sSubSup><m:e>' + mathrun('P') + '</m:e><m:sub>' + mathrun('t') + '</m:sub><m:sup>' + mathrun('2') + '</m:sup></m:sSubSup></m:e></m:rad></m:oMath>'
        result = extract_original('root.docx', docx('<w:p>' + xml + '</w:p>'))
        self.assertIn(r'\sqrt{{P}_{t}^{2}}', result['clauses'][0]['text'])
        self.assertNotIn('discarded-degree', result['clauses'][0]['text'])

    def test_unsupported_formula_never_indexes_misleading_partial_math(self):
        xml = '<m:oMath>' + mathrun('ACC=') + '<m:unhandled>' + mathrun('1/WRONG') + '</m:unhandled></m:oMath>'
        result = extract_original('unknown.docx', docx('<w:p>' + xml + '</w:p>'))
        self.assertEqual(result['clauses'][0]['text'], '【公式未完整提取，请核对原件】')
        self.assertFalse(result['formulas'][0]['complete'])
        self.assertEqual(as_knowledge(result)[1], 'needs_ocr')
        self.assertNotIn('WRONG', result['clauses'][0]['text'])

    def test_final_view_and_interleaved_table_order(self):
        changes = '<w:p><w:r><w:t>保留</w:t></w:r><w:del><w:r><w:delText>删除</w:delText></w:r>' + formula() + '</w:del><w:ins><w:r><w:t>新增</w:t></w:r></w:ins></w:p>'
        table = '<w:tbl><w:tr><w:tc><w:tcPr><w:gridSpan w:val="2"/></w:tcPr>' + paragraph('表头') + '</w:tc></w:tr><w:tr><w:trPr><w:del/></w:trPr><w:tc>' + paragraph('删除行') + '</w:tc></w:tr><w:tr><w:tc><w:p>' + formula() + '</w:p></w:tc></w:tr></w:tbl>'
        result = extract_original('changes.docx', docx(changes + table + paragraph('表后')))
        self.assertEqual([c['kind'] for c in result['clauses']], ['paragraph', 'table', 'paragraph'])
        self.assertEqual(result['clauses'][0]['text'], '保留新增')
        text = '\n'.join(c['text'] for c in result['clauses'])
        self.assertNotIn('删除', text)
        self.assertEqual(result['coverage']['formulas'], 1)
        table_anchor = result['clauses'][1]['anchor']
        self.assertEqual(len(table_anchor['rows']), 2)
        self.assertEqual(table_anchor['cells'][0]['grid_span'], 2)
        self.assertIn('/w:tr[3]/w:tc[1]/w:p[1]', result['formulas'][0]['locator'])

    def test_alternate_content_not_duplicated(self):
        body = '<mc:AlternateContent><mc:Choice Requires="w">' + paragraph('采用分支') + '</mc:Choice><mc:Fallback>' + paragraph('重复备用') + '</mc:Fallback></mc:AlternateContent>'
        result = extract_original('alternate.docx', docx(body))
        self.assertEqual([c['text'] for c in result['clauses']], ['采用分支'])

    def test_deleted_math_control_is_excluded_in_final_view(self):
        removed = '<m:oMath><m:rad><m:radPr><m:ctrlPr><w:del w:id="9"/></m:ctrlPr></m:radPr><m:e><m:f><m:num/><m:den/></m:f></m:e></m:rad></m:oMath>'
        result = extract_original('deleted-formula.docx', docx('<w:p>' + removed + '</w:p>' + paragraph('最终正文')))
        self.assertEqual(result['coverage']['formulas'], 0)
        self.assertEqual([c['text'] for c in result['clauses']], ['最终正文'])
        self.assertGreater(result['coverage']['deleted_containers_excluded'], 0)
        self.assertEqual(result['coverage']['raw_math_objects'], 1)
        self.assertIn('xml', result['excluded_empty_formulas'][0])

    def test_deleted_control_property_does_not_silently_drop_visible_math(self):
        revised = '<m:oMath><m:rad><m:radPr><m:ctrlPr><w:del w:id="9"/></m:ctrlPr></m:radPr><m:e>' + mathrun('P') + '</m:e></m:rad></m:oMath>'
        result = extract_original('ambiguous.docx', docx('<w:p>' + revised + '</w:p>'))
        self.assertEqual(result['coverage']['formulas'], 1)
        self.assertEqual(result['coverage']['formulas_complete'], 0)
        self.assertEqual(result['clauses'][0]['text'], '【公式未完整提取，请核对原件】')
        self.assertIn('P', result['formulas'][0]['xml'])

    def test_table_content_control_keeps_original_cell_order(self):
        table = '<w:tbl><w:sdt><w:sdtContent><w:tr><w:tc><w:sdt><w:sdtContent>' + paragraph('控件单元格') + '<w:p>' + formula() + '</w:p></w:sdtContent></w:sdt></w:tc></w:tr></w:sdtContent></w:sdt></w:tbl>'
        result = extract_original('controls.docx', docx(table))
        self.assertEqual(result['coverage']['formulas_complete'], 1)
        self.assertIn('控件单元格\n【公式：', result['clauses'][0]['anchor']['rows'][0][0])

    def test_picture_caption_and_hash_do_not_claim_pixel_text(self):
        result = extract_original('image.docx', pictured())
        self.assertEqual(result['coverage']['images_not_ocr'], 1)
        self.assertFalse(result['coverage']['complete'])
        image = result['images'][0]
        self.assertEqual(image['image_part'], 'word/media/image1.png')
        self.assertEqual(image['image_sha256'], hashlib.sha256(b'synthetic-pixel-fixture').hexdigest())
        self.assertEqual(image['caption_candidates'][0]['text'], '图1 预测过程')
        self.assertEqual(image['text_status'], 'not_ocr')
        self.assertNotIn('图题不是图内文字', result['clauses'][1]['text'])
        self.assertEqual(as_knowledge(result)[1], 'needs_ocr')

    def test_reviewed_picture_partial_full_and_reject_wrong_pixels(self):
        raw = pictured()
        result = extract_original('image.docx', raw)
        image = result['images'][0]
        review = {key: image[key] for key in ('original_sha256', 'image_sha256', 'part', 'image_part', 'locator')}
        review.update(method='human_technical_transcription', scope='partial_visible_text', text='只复核此块文字', reviewer='软件测试复核人', reviewed_at='2026-12-04T01:00:00Z')
        partial = extract_original('image.docx', raw, reviewed_images=[review])
        self.assertEqual(partial['coverage']['images_text_partial'], 1)
        self.assertFalse(partial['coverage']['complete'])
        self.assertIn('人工技术复核摘录', partial['clauses'][1]['text'])
        complete = extract_original('image.docx', raw, reviewed_images=[dict(review, scope='full_visible_text')])
        self.assertEqual(complete['coverage']['images_text_complete'], 1)
        self.assertTrue(complete['coverage']['complete'])
        with self.assertRaisesRegex(ValueError, '未匹配'):
            extract_original('image.docx', raw, reviewed_images=[dict(review, image_sha256='0' * 64)])

    def test_ppt_preserves_presentation_order_table_and_picture_position(self):
        result = extract_original('slides.pptx', slides())
        self.assertEqual(result['coverage']['slides'], 2)
        self.assertEqual(result['clauses'][0]['text'], '先展示第二部件')
        self.assertEqual(result['clauses'][-1]['text'], '后展示第一部件')
        self.assertEqual(result['coverage']['tables'], 1)
        image = result['images'][0]
        self.assertEqual(image['slide'], 1)
        self.assertEqual(image['shape_id'], '8')
        self.assertEqual(image['part'], 'ppt/slides/slide2.xml')
        self.assertIn('/p:pic[1]', image['locator'])
        self.assertTrue(all(c['kind'] in ('paragraph', 'table') for c in as_knowledge(result)[0]))

    def test_extraction_fingerprint_is_stable_and_projection_does_not_mutate_it(self):
        raw = docx(paragraph('正文') + '<w:p>' + formula() + '</w:p>')
        a = extract_original('test.docx', raw)
        unchanged = copy.deepcopy(a)
        as_knowledge(a)
        self.assertEqual(a, unchanged)
        self.assertEqual(a['extraction_sha256'], extract_original('test.docx', raw)['extraction_sha256'])

    def test_entities_and_macros_are_rejected_without_execution(self):
        with self.assertRaisesRegex(ValueError, '实体'):
            extract_original('bad.docx', package({'word/document.xml': '<!DOCTYPE x [<!ENTITY bad "leak">]><x/>'}))
        with self.assertRaisesRegex(ValueError, '可执行'):
            extract_original('bad.docx', package({'word/vbaProject.bin': b'never execute'}))


class DevelopmentImportDisabledTests(unittest.TestCase):
    def test_no_business_import_or_reindex_of_requirements(self):
        with self.assertRaisesRegex(ValueError,'禁止导入业务知识库'):import_project_documents('not-read.json')
        with self.assertRaisesRegex(ValueError,'不允许重新接入'):reindex_project_documents('not-read.json')


if __name__=='__main__':unittest.main()
