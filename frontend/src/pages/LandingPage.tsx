import React from "react";
import type { AuthMode } from "../types";
import { Brand } from "../components/common/Brand";
import { RippleButton } from "../components/common/RippleButton";
import { ExpertNode } from "../components/common/ExpertNode";

export function Landing({ onNavigate }: { onNavigate: (mode: AuthMode) => void }) {
  return (
    <main className="landing-page">
      <nav className="landing-nav">
        <Brand />
        <div>
          <button className="nav-login" onClick={() => onNavigate("login")}>
            Login
          </button>
          <RippleButton className="gradient-button" onClick={() => onNavigate("register")}>
            Get Started
          </RippleButton>
        </div>
      </nav>
      <section className="hero">
        <div className="orbit orbit-one" />
        <div className="orbit orbit-two" />
        <p className="hero-pill">
          AI AGENT <i /> THREE EXPERTS <i /> TRUSTED ANSWERS
        </p>
        <h1>
          <span>Building a Trusted Path</span>
          <span>with Expert Agents.</span>
        </h1>
        <p className="hero-copy">
          Upload your documents. Our AI Agent collaborates with three specialized experts to deliver accurate,
          source-grounded answers.
        </p>
        <RippleButton className="explore-button" onClick={() => onNavigate("register")}>
          EXPLORE <span>{"\u2192"}</span>
        </RippleButton>
        <div className="expert-network">
          <svg className="network-lines" viewBox="0 0 900 270" preserveAspectRatio="none" aria-hidden="true">
            <path d="M450 120 C350 120 330 180 190 168" />
            <path d="M450 120 C550 120 570 180 710 168" />
            <path d="M450 124 L450 228" />
          </svg>
          <ExpertNode
            kind="academic"
            title="Academic Expert"
            description="Deep understanding of concepts and theories"
          />
          <div className="ai-core">
            <span className="bot-icon">
              <svg viewBox="0 0 48 48">
                <path d="M24 8v6M15 18h18a7 7 0 0 1 7 7v10a7 7 0 0 1-7 7H15a7 7 0 0 1-7-7V25a7 7 0 0 1 7-7Z" />
                <circle cx="18" cy="29" r="2" />
                <circle cx="30" cy="29" r="2" />
                <path d="M18 36h12" />
              </svg>
            </span>
            <strong>AI Agent</strong>
            <small>Coordinates &amp; synthesizes</small>
          </div>
          <ExpertNode
            kind="requirement"
            title="Requirement Expert"
            description="Analyzes requirements and checks conflicts"
          />
          <ExpertNode
            kind="enterprise"
            title="Enterprise Expert"
            description="Practical constraints and industry best practices"
          />
        </div>
      </section>
    </main>
  );
}

export const LandingPage = Landing;
