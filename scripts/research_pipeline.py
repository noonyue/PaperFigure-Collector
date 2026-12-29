#!/usr/bin/env python3
"""Search, screen, collect authorized figures and build the existing private gallery."""
from __future__ import annotations

import argparse
from dataclasses import replace
from datetime import datetime
import importlib
from pathlib import Path
import os
from uuid import uuid4

import requests
from lxml import etree
import yaml

import collect_figures as core
from publisher_adapters import run_one
from figure_audit import audit
from gallery_data import read_source
from gallery_generator import generate
from inventory import Inventory, read_expected_index
from journal_registry import JournalRegistry
from paper_deduplication import deduplicate
from paper_screening import screen
from records import ArticleRevision, file_sha256, read_json, write_json
from research_request import from_prompt, load_request, make_request
from screening_report import save_screening
from search_providers.common import Client, PaperRecord, ProviderError, boolean_query, timestamp
from search_providers.crossref import lookup
from search_report import render_report
from supplementary_extractor import extract
from vor_audit import normalize_doi

ROOT=Path(__file__).resolve().parents[1]
FAILURES=(OSError,ValueError,TypeError,AttributeError,KeyError,RuntimeError,requests.RequestException,etree.XMLSyntaxError)


def new_run(parent):
    target=parent/(datetime.now().strftime("research-%Y%m%d-%H%M%S-")+uuid4().hex[:8])
    target.mkdir(parents=True)
    return target


def search_run(request, folder, *, refresh=False, dry=False, client=None):
    plan={"created_at":timestamp(),"request":request.as_dict(),
          "expanded_journals":sorted(JournalRegistry().expand(request.journals)),
          "mode":"dry_run" if dry else "search",
          "planned_queries":{name: (request.query_text if name=="crossref" or
            name=="openalex" and request.openalex_mode=="semantic" else boolean_query(request,name))
            for name in request.providers}}
    write_json(folder/"search_plan.json",plan)
    if dry: return []
    net=client or Client(folder.parent/".search-cache",refresh=refresh)
    rows=[]
    stats={}
    for name in request.providers:
        module=importlib.import_module(f"search_providers.{name}")
        before=len(rows)
        error=None
        try:
            for item in module.search(net,request): rows.append(item)
        except ProviderError as exc:
            error=str(exc)
        except FAILURES as exc:
            error=f"{name}: {type(exc).__name__}"
        count=len(rows)-before
        stats[name]={"records":count,"query_hits":net.hits.get(name),"error":error,
                     "status":"partial" if count and error else "failed" if error else "ok"}
    write_json(folder/"search_candidates.json",{"records":[row.as_dict() for row in rows]})
    write_json(folder/"search_log.json",{"started_at":plan["created_at"],"finished_at":timestamp(),
               "providers":stats,"raw_count":len(rows),"requests":net.events})
    return rows


def loaded_request(folder):
    return make_request(read_json(folder/"search_plan.json")["request"])


def screen_run(folder, *, max_papers=None, strict=False, refresh=False, client=None, verify=True):
    request=loaded_request(folder)
    if max_papers is not None or strict:
        request=make_request({**request.as_dict(),
             "max_papers":max_papers if max_papers is not None else request.max_papers,
             "journal_match_mode":"strict" if strict else request.journal_match_mode})
    plan=read_json(folder/"search_plan.json")
    log=read_json(folder/"search_log.json")
    candidates=folder/"search_candidates.json"
    records=[PaperRecord(**row) for row in read_json(candidates)["records"]]
    cache=folder/"deduplication.json"
    fingerprint=file_sha256(candidates)
    saved={}
    if cache.is_file() and not refresh:
        try: saved=read_json(cache)
        except (OSError,ValueError): pass
    if saved.get("version")==1 and saved.get("source_sha256")==fingerprint and isinstance(saved.get("papers"),list):
        grouped=saved["papers"]
    else:
        grouped=deduplicate(records)
        write_json(cache,{"version":1,"source_sha256":fingerprint,"papers":grouped})
    decisions,counts=screen(grouped,request)
    registry=JournalRegistry()
    if verify and "crossref" in request.providers:
        net=client or Client(folder.parent/".search-cache",refresh=refresh)
        for item in (row for row in decisions if row["screening_status"]=="included" and row["doi"]):
            try:
                confirmed=lookup(net,item["doi"])
                exact=confirmed.doi==item["doi"]
                approved,name,basis=registry.matches(request.journals,confirmed.journal,confirmed.issn)
                expanded=request.journal_match_mode=="prefer" and request.allow_journal_expansion
                agrees=(exact and basis!="conflicting_issn" and
                        (not request.journals or approved or expanded))
                item["crossref_check"]={"status":"verified" if agrees else "conflicting",
                                        "matched_journal":name,"evidence":confirmed.as_dict()}
                if not agrees or confirmed.retracted is True and not request.include_retracted:
                    item["screening_status"]="needs_review"
                    item["exclusion_reason"].append("crossref_metadata_conflict")
                    counts["included"]-=1
                    counts["needs_review"]=counts.get("needs_review",0)+1
            except ProviderError as exc:
                item["crossref_check"]={"status":"unavailable","reason":str(exc)}
            except FAILURES as exc:
                item["crossref_check"]={"status":"unavailable","reason":type(exc).__name__}
        log["doi_verification_requests"]=net.events
    plan["request"]=request.as_dict()
    plan["expanded_journals"]=sorted(registry.expand(request.journals))
    log.update(duplicate_count=len(records)-len(grouped),unique_count=len(grouped),screening_counts=counts,
               doi_before=sum(bool(x.doi) for x in records),doi_after=sum(bool(x["doi"]) for x in grouped))
    write_json(folder/"search_plan.json",plan)
    write_json(folder/"search_log.json",log)
    write_json(folder/"screening.json",{"papers":decisions})
    included=save_screening(folder,decisions)
    render_report(folder,plan,log,decisions)
    return included


def collect_open_archive(session, paper, base, request):
    identifier=paper.get("doi") or paper.get("pmid") or paper.get("pmcid")
    contact=os.environ.get("PFC_CONTACT_EMAIL","")
    pmc=paper.get("pmcid") or core.resolve_pmcid(session,identifier,contact)
    edition,meta,xml=core.select_version(session,pmc)
    if core.is_yes(meta.get("is_manuscript")) and not request.allow_author_manuscript:
        raise PermissionError("PMC copy is an author manuscript; collection option is off")
    if core.is_yes(meta.get("is_retracted")) and not request.include_retracted:
        raise PermissionError("PMC edition is marked retracted")
    if not core.is_yes(meta.get("is_pmc_openaccess")) or str(meta.get("license_code","")).upper()=="TDM":
        raise PermissionError("No authorized PMC Open Access image package for this edition")
    return run_one(session,identifier,base,"pmc",request.include_supplementary,contact,
                   reviewed_pmc=(edition,meta,xml),figure_categories=set(request.figure_categories))


def enrich(manifest, paper, result):
    data=read_json(manifest)
    index=data["metadata"]
    fields={"title":paper.get("title"),"authors":paper.get("authors"),"journal":paper.get("canonical_journal"),
            "publication_date":paper.get("publication_date"),"pmid":paper.get("pmid"),"abstract":paper.get("abstract"),
            "publisher":paper.get("publisher"),"collection_status":result["status"],"collection_reason":result.get("reason")}
    index.update({key:value for key,value in fields.items() if value and not index.get(key)})
    write_json(manifest,data)


def fallback(folder,paper,result):
    item=folder/"metadata"/(paper["paper_id"].split(":")[-1]+".inventory.json")
    item.parent.mkdir(exist_ok=True)
    rev=ArticleRevision(f"discovery:{paper['paper_id'].split(':')[-1]}",paper.get("version_kind") or "unknown",
        paper.get("doi"),pmid=paper.get("pmid"),pmcid=paper.get("pmcid"),publisher=paper.get("publisher"),
        journal=paper.get("canonical_journal"),publication_date=paper.get("publication_date"),
        source_id=paper.get("source_database"),source_url=paper.get("full_text_url"))
    write_json(item,{**Inventory(rev).to_dict(),"metadata":{
        "title":paper.get("title"),"abstract":paper.get("abstract"),"authors":paper.get("authors"),"article_license":paper.get("license"),
        "collection_status":result["status"],"collection_reason":result.get("reason")}})
    return item


def internal_path(folder,value):
    path=(folder/value).resolve()
    if not path.is_relative_to(folder.resolve()):
        raise ValueError("Collection checkpoint path escapes the run")
    return path


def collection_reason(error):
    if isinstance(error,requests.RequestException):
        return f"PMC request failed ({error.response.status_code if error.response is not None else type(error).__name__})"
    if isinstance(error,(PermissionError,LookupError)): return str(error)
    return type(error).__name__


def newest_gallery(folder):
    chosen=folder/"gallery"
    n=2
    while chosen.exists():
        chosen=folder/f"gallery-{n}"
        n+=1
    return chosen


def collect_run(folder, *, yes=False, dry=False, refresh=False, collector=None,
                verification_index=None, attachments=(), max_papers=None, strict=False):
    request=loaded_request(folder)
    papers=read_json(folder/"papers.json")["papers"]
    selected=[p for p in papers if p.get("screening_status")=="included" and (
        not strict or not request.journals or p.get("ranking_explanation",{}).get("journal_match"))]
    if max_papers is not None:
        if not 1<=max_papers<=500: raise ValueError("Invalid max_papers")
        selected=selected[:max_papers]
    if dry: return {"planned":len(selected),"mode":"dry_run"}
    if selected and not yes:
        try: accepted=input(f"Collect authorized media for {len(selected)} papers? [y/N] ").strip().casefold()
        except EOFError: accepted=""
        if accepted not in {"y","yes"}: return {"planned":len(selected),"mode":"cancelled"}
    index=read_expected_index(verification_index) if verification_index else {}
    checkpoint=folder/"collection_state.json"
    state=read_json(checkpoint).get("papers",{}) if checkpoint.exists() else {}
    current=[]
    source_inputs=[]
    audit_paths=[]
    collector=collector or collect_open_archive
    with core.session() as session:
        for paper in selected:
            key=paper["paper_id"]
            prior=state.get(key,{})
            needs_work=refresh or prior.get("status")!="downloaded" or not prior.get("manifest")
            manifest=None
            if not needs_work:
                try: manifest=internal_path(folder,prior["manifest"])
                except (OSError,ValueError): pass
                needs_work=not (manifest and manifest.is_file())
            if needs_work:
                base=folder/"collections"/key.split(":")[-1]/uuid4().hex
                result={"paper_id":key,"doi":paper.get("doi"),"status":"failed","at":timestamp()}
                try:
                    path,stats=collector(session,paper,base,request)
                    manifest=path/"manifest.json"
                    baseline=read_json(manifest)
                    result.update(counts=stats,reason="; ".join(baseline.get("errors") or []) or None)
                    if stats.get("downloaded_media_files",0):
                        result["status"]="downloaded" if stats.get("complete") else "partial"
                    elif not result["reason"]:
                        result["reason"]="No verified media acquired from the authorized source"
                    if not baseline["metadata"].get("selected_version") and result["status"]=="failed":
                        manifest=None
                    if manifest: enrich(manifest,paper,result)
                except (*FAILURES,LookupError) as error:
                    result["reason"]=collection_reason(error)
                    manifest=None
                if manifest is None: manifest=fallback(folder,paper,result)
                result["manifest"]=manifest.relative_to(folder).as_posix()
                state[key]=result
                write_json(checkpoint,{"papers":state})
            else:
                result=prior
            current.append(result)
            source_inputs.append((manifest,None))
            try:
                model=read_source(manifest).inventory
                identity=(normalize_doi(model.revision.doi),model.revision.revision_id)
                if ref:=index.get(identity):
                    categories=set(request.figure_categories)
                    scope={k:v for k,v in ref.scope.items() if k in categories}
                    if scope:
                        output=folder/"audits"/(key.split(":")[-1]+".json")
                        output.parent.mkdir(exist_ok=True)
                        report=audit(replace(ref,scope=scope,figures=tuple(
                            row for row in ref.figures if row.category in scope)),model,manifest.parent)
                        write_json(output,report.to_dict())
                        audit_paths.append(output)
                if request.include_supplementary:
                    for attachment in attachments:
                        if (normalize_doi(attachment.get("doi")),attachment.get("revision_id"))!=identity: continue
                        path=Path(attachment["path"])
                        target=folder/"attachments"/key.split(":")[-1]
                        inv=extract(model.revision,path,target,source_url=attachment.get("source_url"),
                                     expected_sha256=attachment["sha256"],attachment_license=attachment.get("license"))
                        name=inv.attachments[0].attachment_id.split(":")[-1]+".inventory.json"
                        source_inputs.append((target/name,target))
            except FAILURES as error:
                result["integration_warning"]=collection_reason(error)
    gallery=newest_gallery(folder)
    dataset=generate(source_inputs,gallery,request.research_topic,audit_paths)
    summary={"at":timestamp(),"papers":current,"gallery":str(gallery.relative_to(folder)/"index.html"),
             "gallery_stats":dataset["stats"],"status":"generated"}
    write_json(folder/"collection_report.json",summary)
    return summary


def add_options(parser):
    parser.add_argument("--max-papers",type=int)
    parser.add_argument("--strict-journal",action="store_true")
    parser.add_argument("--force-refresh",action="store_true")
    parser.add_argument("--dry-run",action="store_true")


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest="command",required=True)
    for name in ("search","screen","collect","run"):
        step=sub.add_parser(name)
        add_options(step)
        if name in {"search","run"}:
            form=step.add_mutually_exclusive_group(required=name=="search")
            form.add_argument("--request",type=Path)
            form.add_argument("--prompt")
            step.add_argument("--output",type=Path,default=Path("runs"))
        if name!="search": step.add_argument("--run-dir",type=Path,required=name!="run")
        if name in {"collect","run"}:
            step.add_argument("--yes",action="store_true")
            step.add_argument("--vor-index",type=Path)
            step.add_argument("--attachments",type=Path,help="JSON with approved local attachments and exact article revisions")
    args=parser.parse_args()
    try:
        if args.command in {"search","run"} and not getattr(args,"run_dir",None):
            if not (args.request or args.prompt): raise ValueError("Supply --request, --prompt or --run-dir")
            req=load_request(args.request) if args.request else from_prompt(args.prompt)
            req=make_request({**req.as_dict(),"max_papers":args.max_papers if args.max_papers is not None else req.max_papers,
                              "journal_match_mode":"strict" if args.strict_journal else req.journal_match_mode})
            folder=new_run(args.output.resolve())
            search_run(req,folder,refresh=args.force_refresh,dry=args.dry_run)
        else:
            folder=args.run_dir.resolve(strict=True)
            if args.command=="run" and (args.request or args.prompt):
                raise ValueError("Resume with --run-dir alone; a new request starts a new run")
            if args.command=="run" and not args.dry_run and (args.force_refresh or
                    not(folder/"search_candidates.json").is_file()):
                search_run(loaded_request(folder),folder,refresh=args.force_refresh)
        if args.command=="screen" and args.dry_run:
            print(loaded_request(folder).research_topic)
        elif args.command in {"screen","run"} and not args.dry_run:
            screen_run(folder,max_papers=args.max_papers,strict=args.strict_journal,refresh=args.force_refresh)
        if args.command in {"collect","run"}:
            if (folder/"papers.json").exists() or not args.dry_run:
                attachments=read_json(args.attachments)["attachments"] if args.attachments else []
                outcome=collect_run(folder,yes=args.yes,dry=args.dry_run,refresh=args.force_refresh,
                                    verification_index=args.vor_index,attachments=attachments,
                                    max_papers=args.max_papers,strict=args.strict_journal)
                print(outcome.get("gallery",outcome.get("mode")))
                if args.command == "run" and outcome.get("gallery") and not args.dry_run:
                    from figure_workflow import finalize_gallery
                    delivery = finalize_gallery(
                        (folder / outcome["gallery"]).parent,
                        include_supplementary=loaded_request(folder).include_supplementary)
                    print("Delivery:", delivery["status"])
                    if not delivery["ready"]:
                        parser.exit(2, "Gallery preview retained. Complete pending translations and offline validation; see delivery_report.json.\n")
        print(folder)
    except (*FAILURES,yaml.YAMLError) as error:
        parser.exit(2,f"{error}\n")


if __name__=="__main__":
    main()
