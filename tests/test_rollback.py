from yearleaf.archive_locator.service import stored
from yearleaf.desk import principal
from yearleaf.gazette_releases.service import head, superseded
from yearleaf.primitives import stable
from tests import Workspace


class TestRollback(Workspace):
    def install_new_version(self):
        self.install_catalog()
        self.desk.stage(self.case['delta'])
        self.desk.release({'expected':1,'batch':self.case['delta']['batch'],'aliases':self.case['aliases_next']})

    def rollback(self):
        return self.desk.restore({'expected':2,'target':1,'at':self.at+220})

    def block(self, target, revision, at):
        return self.desk.update({'event':'stop-'+target,'kind':'block','target':target,
                                 'revision':revision,'at':at,'data':{}})

    def archive_query(self, who=None, **extra):
        request = {**self.case['normal'],'query':'查 复核','request':'archive-lookup','at':self.at+230}
        return self.desk.lookup({**request,**extra}, who or self.reader)

    def owner(self):
        return ':'.join((self.reader.market,self.reader.role,self.reader.name))

    def test_restore_reports_taken_down_editions(self):
        self.install_new_version()
        restored = self.rollback()
        self.assertEqual(restored['superseded_editions'],[2])
        with self.desk.store.transaction() as tx:
            self.assertEqual([old.number for old in superseded(tx,head(tx))],[2])

    def test_no_lineage_fallback_without_a_restore(self):
        self.install_catalog()
        result = self.archive_query(at=self.at)
        self.assertEqual(result['status'],'insufficient_evidence')
        self.assertEqual(result['metrics']['considered'],0)
        self.assertEqual(result['retrieval_paths']['lineage'],0)

    def test_archive_lookup_recovers_same_lineage_old_page(self):
        # The new abbreviation only matches the rolled-back desk-a revision;
        # the archive lookup recovers the usable old page of the same lineage.
        self.install_new_version()
        self.block('desk-a',2,self.at+160)
        self.rollback()
        result = self.archive_query()
        self.assertEqual([row['key'] for row in result['rows']],['desk-b'])
        self.assertEqual(result['rows'][0]['reason'],'ORIGINAL_PAGE')
        self.assertEqual(result['rows'][0]['sources'],['lineage'])
        self.assertEqual(result['retrieval_paths']['lineage'],1)

    def test_same_volume_entry_without_lineage_is_held_for_review(self):
        self.install_new_version()
        self.block('desk-a',2,self.at+160)
        self.rollback()
        result = self.archive_query()
        self.assertEqual(result['filters'],{'LINEAGE_EVIDENCE_INSUFFICIENT':1})
        archival = result['business_checks']['archival']
        self.assertEqual(archival['lineage_review'],['work-notice'])
        self.assertEqual(archival['dispositions']['LINEAGE_EVIDENCE_INSUFFICIENT'],1)
        portions = result['metrics']
        self.assertEqual(portions['considered'],portions['eligible']+portions['withheld'])

    def test_fallback_recovers_the_serving_revision_of_a_rolled_back_page(self):
        self.install_new_version()
        self.rollback()
        result = self.archive_query()
        self.assertEqual([row['key'] for row in result['rows']],['desk-a'])
        self.assertEqual(result['rows'][0]['reason'],'LATEST_CORRECTION')
        self.assertEqual(result['rows'][0]['revision'],1)
        self.assertEqual(result['filters']['SUPERSEDED_PRINT'],1)
        self.assertEqual(result['business_checks']['archival']['lineage_review'],['work-notice'])

    def test_new_version_restrictions_still_apply_after_rollback(self):
        # Block and access-narrowing recorded against the new edition keep
        # the pages out of every recall lane, including the lineage fallback.
        reviewer = principal('reviewer','testing-desk')
        self.install_new_version()
        self.block('desk-a',2,self.at+160)
        self.block('restricted-proof',1,self.at+165)
        self.desk.update({'event':'narrow-desk-b','kind':'access','target':'desk-b','revision':1,
                          'at':self.at+170,'data':{'roles':['reviewer']}})
        self.rollback()
        reader_result = self.archive_query()
        self.assertEqual(reader_result['rows'],[])
        self.assertEqual(reader_result['business_checks']['archival']['lineage_review'],['work-notice'])
        reviewer_result = self.archive_query(who=reviewer,request='archive-lookup-reviewer')
        self.assertEqual([row['key'] for row in reviewer_result['rows']],['desk-b'])
        self.assertEqual(reviewer_result['rows'][0]['sources'],['lineage'])

    def test_followup_marks_only_superseded_edition_receipts(self):
        self.install_catalog()
        old = self.desk.lookup({**self.case['normal'],'request':'receipt-v1'},self.reader)
        self.desk.stage(self.case['delta'])
        self.desk.release({'expected':1,'batch':self.case['delta']['batch'],'aliases':self.case['aliases_next']})
        issued = self.desk.lookup({**self.case['normal'],'request':'receipt-v2','at':self.at+150},self.reader)
        self.assertEqual(issued['edition'],2)
        self.rollback()
        recheck_new = self.desk.lookup({**self.case['normal'],'request':'recheck-new','query':'还有呢',
                                        'follows':'receipt-v2','at':self.at+240},self.reader)
        recheck_old = self.desk.lookup({**self.case['normal'],'request':'recheck-old','query':'还有呢',
                                        'follows':'receipt-v1','at':self.at+250},self.reader)
        self.assertTrue(recheck_new['query']['edition_mismatch'])
        self.assertEqual(recheck_new['query']['previous_edition'],2)
        self.assertFalse(recheck_old['query']['edition_mismatch'])
        self.assertEqual(recheck_old['query']['previous_edition'],1)
        with self.desk.store.transaction() as connection:
            kept_new = stored(connection,self.owner(),'receipt-v2')
            kept_old = stored(connection,self.owner(),'receipt-v1')
        self.assertEqual(kept_new['edition'],2)
        self.assertEqual(kept_old['edition'],1)
        self.assertEqual(stable(kept_new['result']),stable(issued))
        self.assertEqual(stable(kept_old['result']),stable(old))

    def test_same_edition_followup_is_not_marked(self):
        self.install_catalog()
        self.desk.lookup({**self.case['normal'],'request':'first-look'},self.reader)
        follow = self.desk.lookup({**self.case['normal'],'request':'second-look','query':'还有呢',
                                   'follows':'first-look'},self.reader)
        self.assertFalse(follow['query']['edition_mismatch'])
        self.assertEqual(follow['query']['previous_edition'],1)

    def test_review_pending_reaches_the_operating_report(self):
        self.install_new_version()
        self.block('desk-a',2,self.at+160)
        self.rollback()
        self.archive_query()
        summary = self.desk.inspect()['traffic']
        self.assertEqual(summary['reason_totals'].get('LINEAGE_EVIDENCE_INSUFFICIENT'),1)
        self.assertEqual(summary['yearbook_pointer']['lineage_review_pending'],1)
