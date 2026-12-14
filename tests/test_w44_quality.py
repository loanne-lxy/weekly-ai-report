import asyncio
import copy
import json
import tempfile
import unittest
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import numpy as np
from filter.quality import prepare_articles, parse_date, report_window, score_number
from filter.event_curator import EventCurator
from event_clustering import coherent_groups, coherence
from filter.scoring import score_event, compute_final_score
from article_db import KnowledgeStore
from generator.report_generator import _query_knowledge_db, select_top_events
from generator.research_observations import synthesize
from main import _dedup_events

TEXT = "The agent evaluates tool execution against independent evidence and reports unsupported claims."

def article(i=0, date="2026-10-22T00:00:00Z"):
    return {"url": f"https://arxiv.org/abs/test{i}", "title": f"Evidence agent {i}",
            "summary": TEXT, "published": date, "source_id": "arxiv:test",
            "date_status": "verified", "source_name": "arxiv"}

def result(indices=None):
    ids = [0] if indices is None else indices
    return {"event_index": 0, "article_indices": ids, "is_relevant": True,
      "same_concrete_event": True, "event_title": "证据检查方法", "breakthrough": "检查工具执行证据。",
      "problem": "识别缺失支持的陈述。", "research_value": "支持研究评测。", "short_summary": "检查执行证据",
      "category": "Agent", "importance": 0, "novelty": 0.4, "impact": 0.5,
      "importance_rationale": "Evidence agent未报告增益", "novelty_rationale": "缺乏历史比较", "impact_rationale": "局限于评测",
      "evidence": [{"index": i, "relevance": 0.95, "reason": "describes evidence checking", "quote": TEXT} for i in ids]}

class QualityTests(unittest.TestCase):
    def test_event_occurrence_changes_recency_without_changing_value(self):
        quote = "The model was released October 16, 2026, with downloadable model weights."
        art = {**article(date="2026-10-25T00:00:00Z"), "summary": quote}
        evt = {"articles": [art], "article_indices": [0]}
        data = result()
        data["evidence"][0]["quote"] = quote
        data["event_occurrence"] = {"basis": "explicit_date", "date": "2026-10-16",
                                    "index": 0, "quote": quote}
        curator = EventCurator(None)
        built = curator._build(evt, data, np.eye(1))
        self.assertEqual(built["event_occurrence"]["start"], "2026-10-16T00:00:00+00:00")
        cutoff = parse_date("2026-10-26T00:00:01Z")
        scores = {**built, "evidence_relevance": 0.95}
        baseline = score_event([art], scores, now=cutoff)
        corrected = score_event([art], scores, now=cutoff, event_occurrence=built["event_occurrence"])
        self.assertEqual(corrected["value_score"], baseline["value_score"])
        self.assertLess(corrected["recency"], baseline["recency"])
        self.assertLess(corrected["final_score"], baseline["final_score"])
        data["event_occurrence"]["date"] = "2026-10-22"
        self.assertNotIn("event_occurrence", curator._build(evt, data, np.eye(1)))

    def test_editorial_metadata_requires_current_member_and_grounded_announcement(self):
        quote = "We're introducing our new flagship model for your most demanding work."
        articles = [article(0), {**article(1), "summary": quote}]
        evt = {"articles": articles, "article_indices": [0, 1]}
        data = result([1])
        data["evidence"][0]["quote"] = quote
        data["event_occurrence"] = {"basis": "announcement", "index": 1, "quote": quote}
        data["reader_significance"] = {"level": "major", "index": 1, "quote": quote,
                                       "reason": "新一代通用旗舰已经正式公布，影响后续模型选型。"}
        curator = EventCurator(None)
        built = curator._build(evt, data, np.eye(2))
        self.assertEqual(built["event_occurrence"]["start"], "2026-10-22T00:00:00+00:00")
        self.assertEqual(built["reader_significance"]["url"], articles[1]["url"])
        data["reader_significance"]["index"] = 0
        self.assertNotIn("reader_significance", curator._build(evt, data, np.eye(2)))
        quote = "We will release our new flagship model next week."
        articles[1]["summary"] = quote
        data["evidence"][0]["quote"] = data["event_occurrence"]["quote"] = quote
        self.assertNotIn("event_occurrence", curator._build(evt, data, np.eye(2)))

    def test_homepage_keeps_score_order_after_occurrence_window_filter(self):
        def event(title, date=None):
            result = {"title": title, "top_eligible": True, "quality_status": "passed"}
            if date:
                timestamp = date + "T00:00:00+00:00"
                result["event_occurrence"] = {"start": timestamp, "end": timestamp}
            return result

        baseline = [event(str(i)) for i in range(6)]
        old_release = event("old review", "2026-10-15")
        outside_cutoff = event("future", "2026-10-27")
        later = event("significant update", "2026-10-24")
        later["reader_significance"] = {"level": "major"}
        ranked = [old_release, outside_cutoff, *baseline, later]
        cutoff = "2026-10-26T00:00:01Z"
        self.assertEqual(select_top_events(ranked, cutoff), baseline[:5])

    def test_reader_significance_uses_same_recommendation_formula_for_news_and_research(self):
        cutoff = parse_date("2026-10-26T00:00:01Z")
        report = article(date="2026-10-24T00:00:00Z")
        thin = {"importance": .4, "novelty": .3, "impact": .4, "evidence_relevance": .85}
        strong = {"importance": .8, "novelty": .8, "impact": .8, "evidence_relevance": .95}
        old = score_event([report], thin, now=cutoff)
        news = score_event([report], thin, now=cutoff, reader_significance={"level": "major"})
        research = score_event([report], strong, now=cutoff, reader_significance={"level": "material"})
        self.assertGreater(news["final_score"], old["final_score"])
        self.assertLess(news["final_score"], research["final_score"])
        self.assertEqual(news["value_score"], old["value_score"])
        self.assertEqual(news["technical_rank_score"], old["final_score"])
        self.assertAlmostEqual(news["final_score"], .6 * news["technical_rank_score"] + .4 * news["reader_score"], places=3)
        undated = score_event([{**report, "published": ""}], thin, now=cutoff,
                              reader_significance={"level": "major"})
        self.assertIsNone(undated["reader_score"])

    def test_exa_requests_exact_frozen_seven_days(self):
        from unittest.mock import patch, AsyncMock
        from types import SimpleNamespace
        from fetcher.extractors import ExaExtractor
        search = AsyncMock(return_value=SimpleNamespace(results=[]))
        with patch.dict("os.environ", {"REPORT_CUTOFF": "2026-10-26T00:00:01Z"}), patch("exa_py.AsyncExa", return_value=SimpleNamespace(search=search)):
            asyncio.run(ExaExtractor().extract(None, {"query": "AI research", "exa_api_key": "test"}))
        args = search.call_args.kwargs
        self.assertEqual(args["start_published_date"], "2026-10-19T00:00:01+00:00")
        self.assertEqual(args["end_published_date"], "2026-10-26T00:00:01+00:00")

    def test_recover_short_body_before_quarantine(self):
        from unittest.mock import patch
        from types import SimpleNamespace
        from filter.quality import recover_short_bodies
        a=article();a["summary"]="Short RSS intro"
        response=SimpleNamespace(text="<article>body</article>",headers={"Content-Type":"text/html"},raise_for_status=lambda:None)
        with patch("requests.get",return_value=response),patch("trafilatura.bare_extraction",return_value=SimpleNamespace(text=TEXT*3,date=None,title="Article")):
            restored=asyncio.run(recover_short_bodies([a]))
        self.assertEqual(restored[0]["raw_extra"]["body_recovery"],"trafilatura")
        self.assertEqual(len(prepare_articles(restored,"2026-10-26T00:00:01Z")[0]),1)

    def test_window_and_rfc(self):
        start,end=report_window("2026-10-26T00:00:01Z")
        self.assertEqual((end-start).days,7)
        self.assertEqual(parse_date("Thu, 22 Oct 2026 19:00:00 GMT").hour,19)
        arts=[article(0,"2026-06-01"), article(1,"2026-09-07"),article(2,"2026-10-27"),article(3,"")]
        accepted,rejected=prepare_articles(arts,end)
        self.assertEqual(len(rejected),3)
        self.assertEqual(accepted[0]["date_status"],"unknown")

    def test_body_hygiene(self):
        a=article();a["summary"]="---\ntitle: wrong\n---\n"+TEXT
        b=article(1);b["summary"]="Pivot News"
        accepted,rejected=prepare_articles([a,b],"2026-10-26T00:00:01Z")
        self.assertEqual(accepted[0]["summary"],TEXT)
        self.assertEqual(rejected[0]["reasons"],["insufficient_body"])

    def test_no_chain_cluster(self):
        angles=np.deg2rad([0,35,70]);v=np.array([np.cos(angles),np.sin(angles)]).T
        groups=coherent_groups([0,1,2],v,.72)
        self.assertEqual(sorted(sum(groups,[])),[0,1,2])
        self.assertGreater(len(groups),1)
        self.assertTrue(all(coherence(g,v)>=.72 for g in groups))

    def test_large_cluster_partition(self):
        v=np.ones((36,3));groups=coherent_groups(list(range(36)),v)
        self.assertEqual(sorted(sum(groups,[])),list(range(36)))
        self.assertLessEqual(max(map(len,groups)),8)

    def test_split_evidence_local_and_zero(self):
        evt={"articles":[article(i) for i in range(3)],"article_indices":[10,20,30]}
        data=result([2]);out=EventCurator(None)._build(evt,data,np.ones((31,2)))
        self.assertEqual(out["article_indices"],[30]);self.assertEqual(out["top_articles"],[0])
        self.assertEqual(out["importance"],0)
        self.assertEqual(out["evidence"][0]["url"],article(2)["url"])

    def test_fabricated_quote_and_unrelated_evidence(self):
        evt={"articles":[article()],"article_indices":[0]};data=result()
        data["evidence"][0]["quote"]="This statement does not appear in the input source"
        with self.assertRaises(ValueError):EventCurator(None)._build(evt,data,np.ones((1,2)))
        data=result();data["evidence"][0]["relevance"]=.2
        with self.assertRaises(ValueError):EventCurator(None)._build(evt,data,np.ones((1,2)))

    def test_research_theme_requires_question_and_member_evidence(self):
        evt={"articles":[article(0),article(1)],"article_indices":[0,1]}
        data=result([0,1]);data.update(grouping_type="research_theme",same_concrete_event=False,
                                      same_research_problem=True,research_question="How can agents verify evidence before acting?")
        out=EventCurator(None)._build(evt,data,np.eye(2))
        self.assertEqual(out["grouping_type"],"research_theme")
        self.assertFalse(out["identity_validation"]["same_event"])
        self.assertTrue(out["identity_validation"]["same_research_problem"])
        data["research_question"]=""
        with self.assertRaises(ValueError):EventCurator(None)._build(evt,data,np.eye(2))
        data["research_question"]="How can agents verify evidence before acting?"
        data["evidence"].pop()
        with self.assertRaises(ValueError):EventCurator(None)._build(evt,data,np.eye(2))

    def test_split_drops_pair_evidence_about_other_children(self):
        evt={"articles":[article(0),article(1)],"article_indices":[0,1],
             "identity_checks":[{"urls":[article(0)["url"],article(1)["url"]]}]}
        out=EventCurator(None)._build(evt,result([0]),np.eye(2))
        self.assertEqual(out["identity_checks"],[])

    def test_large_partition_preserves_coverage_without_size_cap(self):
        class PartitionLLM:
            def chat(self,*args):return json.dumps([{"article_indices":list(range(9)),"shared_problem":"memory retrieval"},{"article_indices":[9],"shared_problem":"unrelated"}])
        evt={"articles":[article(i) for i in range(10)],"article_indices":list(range(100,110))}
        groups=asyncio.run(EventCurator(PartitionLLM())._partition_large(evt))
        self.assertEqual([len(e["articles"]) for e in groups],[9,1])
        self.assertEqual([i for e in groups for i in e["article_indices"]],list(range(100,110)))

    def test_invalid_large_partition_keeps_original_for_full_review(self):
        class BadPartition:
            def chat(self,*args):return '[{"article_indices":[0,0]}]'
        evt={"articles":[article(i) for i in range(9)],"article_indices":list(range(9))}
        groups=asyncio.run(EventCurator(BadPartition())._partition_large(evt))
        self.assertEqual(groups,[evt])

    def test_pair_review_is_passed_to_final_group_curator(self):
        captured=[]
        class LLM:
            def chat(self,system,user):
                captured.append(json.loads(user.split("INPUT:\n",1)[1]))
                data=result([0,1]);data.update(grouping_type="research_theme",same_research_problem=True,research_question="How can agents verify evidence before acting?")
                return json.dumps([data])
        arts=[article(0),article(1)]
        evt={"articles":arts,"article_indices":[0,1],"identity_verified":True,
             "identity_checks":[{"urls":[a["url"] for a in arts],"relation":"same_research_problem",
                                 "identity":"agent evidence checking", "reason":"same bounded problem", "quotes":[TEXT,TEXT]}]}
        out=asyncio.run(EventCurator(LLM()).curate_events([evt],np.eye(2)))
        self.assertEqual(len(out),1)
        self.assertEqual(captured[0][0]["reviewed_pairs"][0]["indices"],[0,1])
        self.assertIn("same_research_problem",captured[0][0]["review_instructions"])

    def test_limits_do_not_invent_rankings_or_non_disclosure(self):
        from filter.quality import grounded_limitations
        arts=[{"summary":"The study reports four case studies and a success rate over 50%."}]
        cleaned=grounded_limitations("仅4个案例；成功率仍低于SOTA；完整基准列表未公开",arts)
        self.assertEqual(cleaned,"仅4个案例")

    def test_priority_oxide_scope_cannot_be_added_to_unrelated_materials(self):
        a=article();a["summary"]="The study investigates ferroelectric CsGeBr3 and aluminum nitride AlN."
        data=result();data["evidence"][0]["quote"]=a["summary"]
        data["research_value"]="为铁电氧化物提供仿真方法。"
        with self.assertRaisesRegex(ValueError,"Unsupported oxide"):
            EventCurator(None)._build({"articles":[a],"article_indices":[0]},data,np.ones((1,2)))

    def test_category_mismatch_cannot_discard_explicit_rl_research(self):
        a=article();a["summary"]="A muscle-driven character policy trained using reinforcement learning."
        data={"article_indices":[0],"is_relevant":False,"relevance_reason":"无法归入五个预定义类别"}
        with self.assertRaisesRegex(ValueError,"Category mismatch"):
            EventCurator(None)._build({"articles":[a],"article_indices":[0]},data,np.ones((1,2)))

    def test_unknown_date_not_top(self):
        a=article();a["date_status"]="unknown"
        out=EventCurator(None)._build({"articles":[a],"article_indices":[0]},result(),np.ones((1,2)))
        self.assertFalse(out["top_eligible"])

    def test_invalid_llm_is_quarantined(self):
        class Bad:
            def chat(self,*args):return "not json"
        evt={"articles":[article()],"article_indices":[0]}
        out=asyncio.run(EventCurator(Bad()).curate_events([evt],np.ones((1,2))))
        self.assertFalse(out[0]["is_relevant"])
        self.assertFalse(out[0]["top_eligible"])

    def test_split_events_not_remerged(self):
        events=[{"title":"same original", "summary":"same original", "articles":[article(i)],"article_indices":[i]} for i in range(2)]
        self.assertEqual(len(_dedup_events(events)),2)

    def test_no_count_or_trending_boost(self):
        scores={"importance":.5,"novelty":.5,"impact":.5,"evidence_relevance":.95}
        a=article();b=copy.deepcopy(a);b["raw_extra"]={"trending_rank":1}
        now=parse_date("2026-10-26T00:00:01Z")
        one=score_event([a],scores,now=now);many=score_event([b]*10,scores,now=now)
        self.assertEqual(one["final_score"],many["final_score"])
        self.assertEqual(many["importance"],.5)
        self.assertEqual(score_number(float("nan")),0)

    def test_weekly_replacement_is_atomic_and_idempotent(self):
        with tempfile.TemporaryDirectory() as temp:
            path=str(Path(temp)/"k.db");db=KnowledgeStore(path)
            a=article();evt=EventCurator(None)._build({"articles":[a],"article_indices":[0]},result(),np.ones((1,2)))
            evt["final_score"]=.3
            for week in ("2026-W43","2026-W44"):
                db.persist_run([], [a], [evt], week, "", [a])
            evt["event_title"]="新事件标题"
            a["summary"] = "Changed content for W44 only"
            for _ in range(2):db.persist_run([], [a], [evt], "2026-W44", "", [a])
            self.assertEqual(db.event_count("2026-W43"),1)
            self.assertEqual(db.event_count("2026-W44"),1)
            data=_query_knowledge_db("2026-W44",path)
            self.assertEqual(sum(map(len,data["articles_by_event"].values())),1)
            e=data["events"][0];self.assertEqual(e["final_score"],.3)
            self.assertEqual(e["evidence"][0]["url"],a["url"])
            historical=_query_knowledge_db("2026-W43",path)
            self.assertEqual(next(iter(historical["articles_by_event"].values()))[0]["summary"],TEXT)
            db.close()

    def test_equal_titles_do_not_collide(self):
        with tempfile.TemporaryDirectory() as temp:
            db=KnowledgeStore(str(Path(temp)/"k.db"))
            arts=[article(0),article(1)]
            events=[EventCurator(None)._build({"articles":[a],"article_indices":[i]},result(),np.ones((2,2))) for i,a in enumerate(arts)]
            db.persist_run([],arts,events,"2026-W44","",arts)
            self.assertEqual(db.event_count("2026-W44"),2)
            db.close()

    def test_missing_domain_signals_retries_even_with_valid_observations(self):
        class Retry:
            calls=0
            def chat(self,*args):
                self.calls+=1
                citations=[{"event_id":str(i),"quote":TEXT} for i in range(2)]
                return json.dumps({"observations":[{"title":"Observation", "citations":citations}]*2,
                    "domain_signals":[] if self.calls==1 else [{"category":"Agent","citations":citations}]})
        llm=Retry()
        events=[{"id":str(i),"top_eligible":True,"quality_status":"passed","title":"x","summary":TEXT,"category":"Agent"} for i in range(2)]
        out=synthesize(llm,events)
        self.assertEqual(llm.calls,2)
        self.assertEqual(len(out["domain_signals"]),1)

    def test_retry_preserves_valid_observations_and_other_domains(self):
        class Retry:
            calls=0
            def chat(self,*args):
                self.calls+=1
                citation=lambda i:{"event_id":str(i),"quote":TEXT}
                if self.calls==1:
                    return json.dumps({"observations":[{"title":"Observation","citations":[citation(0),citation(1)]}]*2,
                        "domain_signals":[{"category":"Agent","citations":[citation(0)]}]})
                return json.dumps({"observations":[],"domain_signals":[{"category":"LLM","citations":[citation(1)]}]})
        llm=Retry()
        events=[{"id":str(i),"top_eligible":True,"quality_status":"passed","title":"x","summary":TEXT,"category":c} for i,c in enumerate(["Agent","LLM"])]
        out=synthesize(llm,events)
        self.assertEqual(llm.calls,2)
        self.assertEqual(out["status"],"validated")
        self.assertEqual(len(out["observations"]),2)
        self.assertEqual({x["category"] for x in out["domain_signals"]},{"Agent","LLM"})

    def test_large_synthesis_uses_bounded_domain_requests(self):
        class Compact:
            sizes=[]
            def chat(self,system,user):
                payload=json.loads(user)
                self.sizes.append(len(payload))
                citations=[{"event_id":e["id"],"quote":TEXT} for e in payload[:2]]
                if len({e["category"] for e in payload})==1:
                    return json.dumps({"domain_signals":[{"category":payload[0]["category"],"citations":citations}],"observations":[]})
                return json.dumps({"observations":[{"title":"Observation","citations":citations}]*2,"domain_signals":[]})
        events=[{"id":str(i),"top_eligible":True,"quality_status":"passed","title":"x","summary":TEXT,"category":str(i//3)} for i in range(12)]
        llm=Compact();out=synthesize(llm,events)
        self.assertEqual(out["status"],"validated")
        self.assertEqual(len(out["domain_signals"]),4)
        self.assertLessEqual(max(llm.sizes),6)

    def test_unbacked_observation_rejected(self):
        class Bad:
            def chat(self,*args):return json.dumps({"observations":[{"citations":[{"event_id":"fake","quote":TEXT}]}]})
        events=[{"id":str(i),"top_eligible":True,"quality_status":"passed","title":"x","summary":TEXT,"category":"Agent"} for i in range(2)]
        self.assertEqual(synthesize(Bad(),events)["observations"],[])

if __name__=="__main__":unittest.main()
