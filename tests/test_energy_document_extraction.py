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


class DocumentReindexTests(unittest.TestCase):
    def test_mixed_original_reviews_bind_each_original_and_reject_foreign_entry(self):
        raw=pictured()
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            members={n:z.read(n) for n in z.namelist()}
        members['word/document.xml']=members['word/document.xml'].replace('图1'.encode(),'图2'.encode())
        other=package(members)
        entries=[];reviews=[]
        for name,data in [('one.docx',raw),('two.docx',other)]:
            target=self.root/name;target.write_bytes(data)
            image=extract_original(name,data)['images'][0]
            review={k:image[k] for k in ('original_sha256','image_sha256','part','image_part','locator')}
            review.update(method='human_technical_transcription',scope='partial_visible_text',text='软件验证同一批次不同原件的图内文字',reviewer='软件测试复核',reviewed_at='2026-12-04T01:00:00Z')
            reviews.append(review);entries.append({'name':name,'path':str(target),'sha256':hashlib.sha256(data).hexdigest()})
        sidecar=self.root/'mixed-review.json';sidecar.write_text(json.dumps(reviews),encoding='utf-8')
        for e in entries:e.update(reviewed_images_file=sidecar.name,reviewed_images_sha256=hashlib.sha256(sidecar.read_bytes()).hexdigest())
        manifest=self.root/'mixed-manifest.json';manifest.write_text(json.dumps(entries),encoding='utf-8')
        result=reindex_project_documents(manifest,self.db,self.kdb)
        self.assertEqual(len(result),2)
        self.assertTrue(all(r['coverage']['images_text_partial']==1 for r in result))
        reviews.append({**reviews[0],'original_sha256':'f'*64})
        sidecar.write_text(json.dumps(reviews),encoding='utf-8')
        for e in entries:e['reviewed_images_sha256']=hashlib.sha256(sidecar.read_bytes()).hexdigest()
        manifest.write_text(json.dumps(entries),encoding='utf-8')
        with self.assertRaisesRegex(ValueError,'本批实际原件'):reindex_project_documents(manifest,self.db,self.kdb)
        with opened(self.db) as c:self.assertEqual(c.execute('SELECT count(*) FROM energy_project_document').fetchone()[0],2)

    def setUp(self):
        from tests.test_energy_workflow import EnergyFlow
        self.f = EnergyFlow(); self.f.setUp()
        self.root, self.db = self.f.root, self.f.db
        self.kdb = self.root / 'knowledge.sqlite3'
        self.env = patch.dict(os.environ, CECEP_KNOWLEDGE_ROOT=str(self.root / 'private'),
                              CECEP_ENERGY_KNOWLEDGE_DB_PATH=str(self.kdb), CECEP_KNOWLEDGE_EMBED_BACKEND='', CECEP_KNOWLEDGE_EMBED_MODEL='')
        self.env.start()
        self.access = core.Access(environments=('research',), visibilities=('internal',), scopes=('energy_project',))

    def tearDown(self):
        self.env.stop(); self.f.tearDown()

    def manifest(self, raw, name='provided.docx', **extra):
        file = self.root / name
        file.write_bytes(raw)
        item = dict(name=name, path=str(file), sha256=hashlib.sha256(raw).hexdigest(), **extra)
        manifest = self.root / 'documents.json'
        manifest.write_text(json.dumps([item]), encoding='utf-8')
        return manifest, item

    def legacy(self, item, text='光伏 功率 电价 价差 项目旧解析正文。'):
        with Store(self.kdb) as store:
            store.initialize()
            metadata = dict(title=item['name'], issuer='用户提供项目材料', document_number='', source_url='', published_at=None,
                            effective_from='2026-12-03', effective_to=None, region='NP15', market='CAISO', scope='energy_project', authority='unverified', environment='research', visibility='internal')
            result = core.upload(store, metadata, 'old-extraction.txt', text.encode(), 'system:provided-project-import', '软件测试旧版', 'energy-project:' + item['sha256'], self.access)
            vid = result['version']['id']
            for cmd in ('submit', 'approve', 'publish'):
                core.publish(store, vid, cmd, 'system:provided-project-import', '测试技术索引', 'old:' + cmd, self.access, True)
        with opened(self.db, write=True) as c:
            c.execute('INSERT INTO energy_project_document VALUES(?,?,?,?,?)', (ident('project_document'), self.f.sid, vid, item['name'], encoded(item)))
        return vid, result['clauses'][0]['id']

    def test_reindex_appends_version_and_keeps_archived_evidence_immutable(self):
        manifest, item = self.manifest(docx(paragraph('光伏 功率 电价 价差 项目真实结构。') + '<w:p>' + formula() + '</w:p>'))
        old, old_clause = self.legacy(item)
        pid = self.f.plan()
        from cecep_console.energy_workflow import mutate
        mutate(self.db, 'archive', pid, dict(self.f.body, confirmed=True, reason='软件测试归档'), self.f.actor, 'archive-extraction-test')
        with opened(self.db) as c:
            old_plan = dict(c.execute('SELECT * FROM energy_plan WHERE id=?', (pid,)).fetchone())
            old_archive = dict(c.execute('SELECT * FROM energy_archive WHERE plan_id=?', (pid,)).fetchone())
        self.assertIn(old_clause, old_plan['evidence_json'])
        result = reindex_project_documents(manifest, self.db, self.kdb)[0]
        again = reindex_project_documents(manifest, self.db, self.kdb)[0]
        self.assertNotEqual(result['version_id'], old)
        self.assertEqual(result['version_id'], again['version_id'])
        with Store(self.kdb) as store:
            new = core.get_version(store, result['version_id'], self.access)
            self.assertEqual(new['parent_version_id'], old)
            self.assertEqual(new['authority'], 'unverified')
            self.assertIsNone(new['published_at'])
            self.assertEqual(core.get_clause(store, old_clause, self.access)['text'], '光伏 功率 电价 价差 项目旧解析正文。')
            row = dict(store.db.execute('SELECT * FROM knowledge_version WHERE version_id=?', (new['id'],)).fetchone())
            self.assertEqual(core.original_path(store, row).read_bytes(), Path(item['path']).read_bytes())
            records = [json.loads(r[0]) for r in store.db.execute("SELECT payload_json FROM ml_object WHERE kind='project_document_extraction'")]
            self.assertEqual(len(records), 1)
            self.assertIn('xml', records[0]['formulas'][0])
        with opened(self.db) as c:
            self.assertEqual(dict(c.execute('SELECT * FROM energy_plan WHERE id=?', (pid,)).fetchone()), old_plan)
            self.assertEqual(dict(c.execute('SELECT * FROM energy_archive WHERE plan_id=?', (pid,)).fetchone()), old_archive)
            self.assertEqual(c.execute('SELECT count(*) FROM energy_project_document').fetchone()[0], 2)

    def test_large_ppt_keeps_actual_original_binding_and_honest_index_artifact(self):
        raw = slides(padding=9 * 1024**2)
        self.assertGreater(len(raw), core.MAX_BYTES)
        manifest, item = self.manifest(raw, 'provided.pptx')
        result = import_project_documents(manifest, self.db, self.kdb)[0]
        self.assertEqual(result['coverage']['images_not_ocr'], 1)
        self.assertFalse(result['coverage']['complete'])
        with Store(self.kdb) as store:
            row = dict(store.db.execute('SELECT * FROM knowledge_version WHERE version_id=?', (result['version_id'],)).fetchone())
            self.assertEqual(row['filename'], 'provided.pptx.结构摘录.txt')
            self.assertEqual(row['media_type'], 'text/plain')
            self.assertLessEqual(row['bytes'], core.MAX_BYTES)
            self.assertIn('结构摘录', core.original_path(store, row).read_text(encoding='utf-8'))
        with opened(self.db) as c:
            record = json.loads(c.execute('SELECT metadata_json FROM energy_project_document').fetchone()[0])
        from cecep_console.energy_imports import checked_file
        self.assertEqual(checked_file(Path(record['path']).parent, Path(record['path']).name, record['sha256']).read_bytes(), raw)

    def test_strict_historical_cutoff_cannot_see_later_project_materials(self):
        manifest, _ = self.manifest(docx(paragraph('光伏预测项目架构要求。')))
        import_project_documents(manifest, self.db, self.kdb)
        found = retrieve(self.db, self.f.sid, '光伏预测', mode='strict', cutoff='2025-01-01T12:00:00Z', access=self.access, knowledge_db=self.kdb)
        self.assertEqual(found['facts'], [])

    def test_latest_binding_is_applied_before_topk_and_never_grants_access(self):
        manifest, item = self.manifest(docx(paragraph('光伏预测新结构要求。')))
        old, _ = self.legacy(item, '\n\n'.join('光伏预测旧片段' + str(i) + '，不应挤占新版本检索。' for i in range(20)))
        new = reindex_project_documents(manifest, self.db, self.kdb)[0]['version_id']
        result = retrieve(self.db, self.f.sid, '光伏预测', mode='reconstruction', cutoff='2025-01-01T12:00:00Z', access=self.access, knowledge_db=self.kdb)
        self.assertTrue(result['facts'])
        self.assertTrue(all('旧片段' not in f['text'] for f in result['facts']))
        self.assertIn('新结构', result['facts'][0]['text'])
        with Store(self.kdb) as store:
            old_result = core.search(store, '光伏预测', self.access, version_ids=[old])
            self.assertTrue(old_result['hits'])
            self.assertTrue(all(h['version_id'] == old for h in old_result['hits']))
            outsider = core.Access(visibilities=('public',), scopes=('energy_project',))
            self.assertEqual(core.search(store, '光伏预测', outsider, version_ids=[new])['hits'], [])

    def test_review_transcription_creates_new_parse_but_not_new_original(self):
        raw = pictured()
        manifest, item = self.manifest(raw)
        first = reindex_project_documents(manifest, self.db, self.kdb)[0]
        image = extract_original('provided.docx', raw)['images'][0]
        review = {k: image[k] for k in ('original_sha256', 'image_sha256', 'part', 'image_part', 'locator')}
        review.update(method='human_technical_transcription', scope='partial_visible_text', text='光伏预测人工核对的局部文字', reviewer='软件测试复核人', reviewed_at='2026-12-04T01:00:00Z')
        sidecar = self.root / 'image-review.json'
        sidecar.write_text(json.dumps([review]), encoding='utf-8')
        item.update(reviewed_images_file=sidecar.name, reviewed_images_sha256=hashlib.sha256(sidecar.read_bytes()).hexdigest())
        manifest.write_text(json.dumps([item]), encoding='utf-8')
        second = reindex_project_documents(manifest, self.db, self.kdb)[0]
        self.assertNotEqual(first['version_id'], second['version_id'])
        self.assertEqual(first['original_sha256'], second['original_sha256'])
        self.assertEqual(second['coverage']['images_text_partial'], 1)
        result = retrieve(self.db, self.f.sid, '光伏预测', mode='reconstruction', cutoff='2025-01-01T12:00:00Z', access=self.access, knowledge_db=self.kdb)
        self.assertTrue(result['facts'])
        self.assertTrue(any('未完整转写' in gap for gap in result['gaps']))
        with Store(self.kdb) as store:
            self.assertEqual(core.get_version(store, second['version_id'], self.access)['parent_version_id'], first['version_id'])


if __name__ == '__main__':
    unittest.main()
