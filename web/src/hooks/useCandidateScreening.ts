"use client";

import { useCallback, useState } from "react";

import { demoScreening } from "@/lib/demo-screening";

export type CandidateAction =
  | "invite_to_interview"
  | "recruiter_review"
  | "not_selected";

export interface CandidateScreening {
  candidate_label: string;
  match_score: number;
  recommended_action: CandidateAction;
  score_breakdown: {
    required_skills: number;
    preferred_skills: number;
    experience: number;
  };
  key_strengths: string[];
  missing_skills: string[];
  matched_required_skills: string[];
  matched_preferred_skills: string[];
  evidence_summary: string[];
  bias_audit: {
    passed: boolean;
    evaluation_factors_used: string[];
    excluded_attributes: string[];
  };
  communication_draft: string;
}

export interface ScreeningResponse {
  job: {
    role_title: string;
    required_skills: string[];
    preferred_skills: string[];
    minimum_years_experience: number;
    role_summary: string;
  };
  candidates: CandidateScreening[];
  scoring_method: string;
  is_demo: boolean;
}

const apiBase = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

async function parseResponse(response: Response): Promise<ScreeningResponse> {
  const payload = (await response.json()) as ScreeningResponse | { detail?: string };
  if (!response.ok) {
    const message = "detail" in payload ? payload.detail : undefined;
    throw new Error(message || "Candidate screening could not be completed.");
  }
  return payload as ScreeningResponse;
}

export function useCandidateScreening() {
  const [screening, setScreening] = useState<ScreeningResponse | null>(null);
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const runDemo = useCallback(async () => {
    setIsLoading(true);
    setError(null);
    try {
      const response = await fetch(`${apiBase}/api/v1/demo-screening`);
      const result = await parseResponse(response);
      setScreening(result);
      return result;
    } catch (requestError) {
      console.warn("TalentBridge demo API unavailable; using the bundled demo dataset.", requestError);
      setScreening(demoScreening);
      return demoScreening;
    } finally {
      setIsLoading(false);
    }
  }, []);

  const screenCandidates = useCallback(async (jobDescription: string, files: File[]) => {
    setIsLoading(true);
    setError(null);
    try {
      const formData = new FormData();
      formData.append("job_description", jobDescription);
      files.forEach((file) => formData.append("candidate_cvs", file));
      const response = await fetch(`${apiBase}/api/v1/screen-candidates`, {
        method: "POST",
        body: formData,
      });
      const result = await parseResponse(response);
      setScreening(result);
      return result;
    } catch (requestError) {
      const message = requestError instanceof Error ? requestError.message : "Candidate screening failed.";
      setError(message);
      return null;
    } finally {
      setIsLoading(false);
    }
  }, []);

  return { error, isLoading, runDemo, screenCandidates, screening };
}
