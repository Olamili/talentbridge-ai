"use client";

import { ChangeEvent, useMemo, useState } from "react";
import {
  BriefcaseBusiness,
  CheckCircle2,
  ChevronRight,
  FileText,
  FlaskConical,
  LoaderCircle,
  ShieldCheck,
  Sparkles,
  Upload,
  UsersRound,
  X,
} from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  CandidateAction,
  CandidateScreening,
  useCandidateScreening,
} from "@/hooks/useCandidateScreening";

const SAMPLE_JOB_DESCRIPTION = "";

const actionStyle: Record<CandidateAction, { label: string; className: string }> = {
  invite_to_interview: {
    label: "Invite to interview",
    className: "border-emerald-400/25 bg-emerald-400/10 text-emerald-300",
  },
  recruiter_review: {
    label: "Recruiter review",
    className: "border-amber-400/25 bg-amber-400/10 text-amber-200",
  },
  not_selected: {
    label: "Not selected",
    className: "border-rose-400/25 bg-rose-400/10 text-rose-200",
  },
};

function Score({ score }: { score: number }) {
  const color = score >= 75 ? "text-emerald-300" : score >= 50 ? "text-amber-200" : "text-rose-200";
  return (
    <div className="flex size-14 shrink-0 flex-col items-center justify-center rounded-md border border-white/10 bg-black/20">
      <span className={`text-lg font-semibold tabular-nums ${color}`}>{score}</span>
      <span className="text-[10px] uppercase tracking-[0.12em] text-zinc-500">match</span>
    </div>
  );
}

function SkillList({ skills, emptyLabel, tone = "default" }: { skills: string[]; emptyLabel: string; tone?: "default" | "alert" }) {
  if (!skills.length) {
    return <span className="text-sm text-zinc-500">{emptyLabel}</span>;
  }

  const className = tone === "alert"
    ? "border-rose-400/20 bg-rose-400/10 text-rose-100"
    : "border-white/10 bg-white/5 text-zinc-200";

  return (
    <div className="flex flex-wrap gap-2">
      {skills.map((skill) => (
        <span className={`rounded-md border px-2 py-1 text-xs ${className}`} key={skill}>
          {skill}
        </span>
      ))}
    </div>
  );
}

function CandidateDetail({ candidate }: { candidate: CandidateScreening }) {
  const action = actionStyle[candidate.recommended_action];

  return (
    <aside className="min-h-[480px] border border-white/10 bg-zinc-950/70 p-5 lg:p-6">
      <div className="flex items-start justify-between gap-4 border-b border-white/10 pb-5">
        <div>
          <p className="text-xs font-medium uppercase tracking-[0.16em] text-zinc-500">Candidate review</p>
          <h2 className="mt-2 text-xl font-semibold text-zinc-100">{candidate.candidate_label}</h2>
          <Badge className={`mt-3 rounded-md border ${action.className}`}>{action.label}</Badge>
        </div>
        <Score score={candidate.match_score} />
      </div>

      <div className="grid gap-5 py-5">
        <section>
          <p className="text-xs font-medium uppercase tracking-[0.14em] text-zinc-500">Score breakdown</p>
          <div className="mt-3 grid grid-cols-3 gap-2">
            {[
              ["Required", candidate.score_breakdown.required_skills, 65],
              ["Preferred", candidate.score_breakdown.preferred_skills, 20],
              ["Experience", candidate.score_breakdown.experience, 15],
            ].map(([label, value, max]) => (
              <div className="border border-white/10 bg-white/[0.03] p-3" key={String(label)}>
                <p className="text-xs text-zinc-500">{label}</p>
                <p className="mt-1 text-lg font-semibold tabular-nums text-zinc-100">{value}/{max}</p>
              </div>
            ))}
          </div>
        </section>

        <section>
          <p className="text-xs font-medium uppercase tracking-[0.14em] text-zinc-500">Evidence highlights</p>
          <ul className="mt-3 grid gap-2 text-sm leading-6 text-zinc-300">
            {candidate.evidence_summary.length ? candidate.evidence_summary.map((item) => (
              <li className="flex gap-2" key={item}>
                <CheckCircle2 className="mt-1 size-3.5 shrink-0 text-emerald-300" />
                <span>{item}</span>
              </li>
            )) : <li className="text-zinc-500">No concise evidence was available.</li>}
          </ul>
        </section>

        <section className="grid gap-3">
          <p className="text-xs font-medium uppercase tracking-[0.14em] text-zinc-500">Strengths</p>
          <SkillList skills={candidate.key_strengths} emptyLabel="No strengths extracted" />
          <p className="pt-1 text-xs font-medium uppercase tracking-[0.14em] text-zinc-500">Skill gaps</p>
          <SkillList skills={candidate.missing_skills} emptyLabel="No required skill gaps" tone="alert" />
        </section>

        <section className="border-t border-white/10 pt-5">
          <div className="flex items-center gap-2 text-emerald-300">
            <ShieldCheck className="size-4" />
            <p className="text-sm font-medium">Blind evaluation passed</p>
          </div>
          <p className="mt-2 text-sm leading-6 text-zinc-400">
            Evaluated from skills evidence and relevant experience. Personal and demographic attributes were excluded.
          </p>
        </section>

        <section className="border-t border-white/10 pt-5">
          <p className="text-xs font-medium uppercase tracking-[0.14em] text-zinc-500">Communication draft</p>
          <p className="mt-3 whitespace-pre-line text-sm leading-6 text-zinc-300">{candidate.communication_draft}</p>
        </section>
      </div>
    </aside>
  );
}

export default function TalentBridgeDashboard() {
  const { error, isLoading, runDemo, screenCandidates, screening } = useCandidateScreening();
  const [jobDescription, setJobDescription] = useState(SAMPLE_JOB_DESCRIPTION);
  const [files, setFiles] = useState<File[]>([]);
  const [selectedCandidate, setSelectedCandidate] = useState<string | null>(null);

  const activeCandidate = useMemo(
    () => screening?.candidates.find((candidate) => candidate.candidate_label === selectedCandidate)
      ?? screening?.candidates[0]
      ?? null,
    [screening, selectedCandidate],
  );

  function handleFiles(event: ChangeEvent<HTMLInputElement>) {
    const nextFiles = Array.from(event.target.files ?? []).filter((file) => file.type === "application/pdf" || file.name.toLowerCase().endsWith(".pdf") || file.name.toLowerCase().endsWith(".docx") || file.type === "application/vnd.openxmlformats-officedocument.wordprocessingml.document");
    setFiles(nextFiles.slice(0, 25));
  }

  async function handleScreening() {
    if (jobDescription.trim().length < 30 || !files.length) {
      return;
    }
    const result = await screenCandidates(jobDescription, files);
    if (result?.candidates[0]) {
      setSelectedCandidate(result.candidates[0].candidate_label);
    }
  }

  async function handleDemo() {
    const result = await runDemo();
    if (result) {
      setJobDescription(SAMPLE_JOB_DESCRIPTION);
      setFiles([]);
      setSelectedCandidate(result.candidates[0]?.candidate_label ?? null);
    }
  }

  return (
    <main className="min-h-screen bg-zinc-950 text-zinc-100">
      <header className="border-b border-white/10 bg-zinc-950/95">
        <div className="mx-auto flex min-h-16 max-w-[1440px] items-center justify-between gap-4 px-4 sm:px-6 lg:px-8">
          <div className="flex items-center gap-3">
            <div className="flex size-9 items-center justify-center rounded-md bg-emerald-400 text-zinc-950">
              <BriefcaseBusiness className="size-5" />
            </div>
            <div>
              <p className="text-base font-semibold text-zinc-100">TalentBridge</p>
              <p className="text-xs text-zinc-500">Consulting</p>
            </div>
          </div>
          <div className="flex items-center gap-2 text-xs text-zinc-400">
            <ShieldCheck className="size-4 text-emerald-300" />
            <span className="hidden sm:inline">Responsible candidate screening</span>
          </div>
        </div>
      </header>

      <div className="mx-auto max-w-[1440px] px-4 py-6 sm:px-6 lg:px-8 lg:py-8">
        <section className="grid gap-6 border-b border-white/10 pb-8 lg:grid-cols-[minmax(0,1fr)_340px]">
          <div>
            <div className="flex items-center gap-2 text-emerald-300">
              <Sparkles className="size-4" />
              <p className="text-xs font-medium uppercase tracking-[0.14em]">Candidate shortlist</p>
            </div>
            <h1 className="mt-3 text-3xl font-semibold tracking-normal text-zinc-50 sm:text-4xl">Screen talent with evidence, not instinct.</h1>
          </div>
          <div className="flex items-start justify-start lg:justify-end hidden">
          </div>
        </section>

        <section className="grid gap-0 border-b border-white/10 py-8 lg:grid-cols-[minmax(0,1fr)_360px]">
          <div className="pr-0 lg:pr-8">
            <div className="flex items-center justify-between gap-4">
              <label className="text-sm font-medium text-zinc-200" htmlFor="job-description">Job description</label>
              <span className="text-xs tabular-nums text-zinc-500">{jobDescription.length}/20,000</span>
            </div>
            <textarea
              className="mt-3 min-h-48 w-full resize-y rounded-md border border-white/10 bg-zinc-900 px-4 py-3 text-sm leading-6 text-zinc-200 outline-none transition focus:border-emerald-300/70 focus:ring-2 focus:ring-emerald-300/15"
              id="job-description"
              maxLength={20_000}
              placeholder="Fill in your job description / job requirements here..."
              onChange={(event) => setJobDescription(event.target.value)}
              value={jobDescription}
            />
          </div>

          <div className="mt-6 border-t border-white/10 pt-6 lg:mt-0 lg:border-t-0 lg:border-l lg:pl-8 lg:pt-0">
            <p className="text-sm font-medium text-zinc-200">Candidate CVs</p>
            <p className="mt-1 text-xs leading-5 text-zinc-500">PDF or DOCX. Up to 25 files, 15 MB each.</p>
            <input accept="application/pdf,.pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document,.docx" className="sr-only" id="candidate-cvs" multiple onChange={handleFiles} type="file" />
            <label className="mt-4 flex h-28 cursor-pointer flex-col items-center justify-center gap-2 rounded-md border border-dashed border-white/20 bg-white/[0.025] text-sm text-zinc-300 transition hover:border-emerald-300/60 hover:bg-emerald-300/[0.04]" htmlFor="candidate-cvs">
              <Upload className="size-5 text-emerald-300" />
              <span>Select CVs</span>
            </label>
            {files.length > 0 && (
              <div className="mt-4 grid gap-2">
                {files.map((file) => (
                  <div className="flex items-center justify-between gap-3 border border-white/10 bg-white/[0.03] px-3 py-2 text-xs text-zinc-300" key={`${file.name}-${file.size}`}>
                    <span className="truncate">{file.name}</span>
                    <button aria-label={`Remove ${file.name}`} className="text-zinc-500 hover:text-rose-200" onClick={() => setFiles((current) => current.filter((item) => item !== file))} title="Remove CV" type="button">
                      <X className="size-4" />
                    </button>
                  </div>
                ))}
              </div>
            )}
            <Button className="mt-5 h-10 w-full rounded-md bg-emerald-400 px-4 text-zinc-950 hover:bg-emerald-300" disabled={isLoading || files.length === 0 || jobDescription.trim().length < 30} onClick={handleScreening}>
              {isLoading ? <LoaderCircle className="size-4 animate-spin" /> : <UsersRound className="size-4" />}
              Screen candidates
            </Button>
          </div>
        </section>

        {error && <div className="mt-6 border border-rose-400/25 bg-rose-400/10 px-4 py-3 text-sm text-rose-100">{error}</div>}

        {screening && activeCandidate ? (
          <section className="pt-8">
            <div className="flex flex-wrap items-end justify-between gap-4 border-b border-white/10 pb-5">
              <div>
                <div className="flex flex-wrap items-center gap-2">
                  <p className="text-xs font-medium uppercase tracking-[0.14em] text-zinc-500">Ranked shortlist</p>
                  {screening.is_demo && <Badge className="rounded-md border border-violet-400/25 bg-violet-400/10 text-violet-200">Demo dataset</Badge>}
                </div>
                <h2 className="mt-2 text-2xl font-semibold text-zinc-100">{screening.job.role_title}</h2>
                <p className="mt-1 text-sm text-zinc-500">{screening.scoring_method}</p>
              </div>
              <div className="flex items-center gap-2 text-sm text-zinc-400">
                <UsersRound className="size-4 text-emerald-300" />
                {screening.candidates.length} candidates evaluated
              </div>
            </div>

            <div className="grid gap-6 pt-6 lg:grid-cols-[minmax(0,1fr)_430px]">
              <div className="border-y border-white/10">
                {screening.candidates.map((candidate, index) => {
                  const action = actionStyle[candidate.recommended_action];
                  const isActive = candidate.candidate_label === activeCandidate.candidate_label;
                  return (
                    <button className={`flex w-full items-center gap-4 border-b border-white/10 p-4 text-left transition last:border-b-0 ${isActive ? "bg-emerald-300/[0.07]" : "hover:bg-white/[0.035]"}`} key={candidate.candidate_label} onClick={() => setSelectedCandidate(candidate.candidate_label)} type="button">
                      <span className="w-5 text-center text-sm font-medium tabular-nums text-zinc-500">{index + 1}</span>
                      <Score score={candidate.match_score} />
                      <div className="min-w-0 flex-1">
                        <div className="flex flex-wrap items-center gap-2">
                          <p className="font-medium text-zinc-100">{candidate.candidate_label}</p>
                          <Badge className={`rounded-md border ${action.className}`}>{action.label}</Badge>
                        </div>
                        <p className="mt-2 truncate text-sm text-zinc-400">
                          {candidate.key_strengths.slice(0, 3).join(" · ")}
                        </p>
                      </div>
                      <ChevronRight className="size-4 shrink-0 text-zinc-500" />
                    </button>
                  );
                })}
              </div>
              <CandidateDetail candidate={activeCandidate} />
            </div>
          </section>
        ) : (
          <section className="flex min-h-64 items-center justify-center border-b border-white/10 py-10 text-center">
            <div>
              <FileText className="mx-auto size-7 text-zinc-600" />
              <p className="mt-3 text-sm text-zinc-400">Your ranked candidate shortlist will appear here.</p>
            </div>
          </section>
        )}
      </div>
    </main>
  );
}
