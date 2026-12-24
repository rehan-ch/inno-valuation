"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useId, useRef, useState } from "react";

import { DimensionAdvice } from "@/components/advice/DimensionAdvice";
import { useMe } from "@/components/app/me-context";
import { gapWords } from "@/components/compass/Compass";
import { Alert } from "@/components/ui/Alert";
import { Badge } from "@/components/ui/Badge";
import type { ReactNode } from "react";
import { buttonClass } from "@/components/ui/Button";
import {
  Card,
  CardDescription,
  CardTitle,
} from "@/components/ui/Card";
import { Change } from "@/components/ui/Change";
import { Loading } from "@/components/ui/Loading";
import { ApiError } from "@/lib/api/client";
import { dimensionHref, getDimension } from "@/lib/api/insights";
import type { DimensionDetailOut, TrendPointOut } from "@/lib/api/types";
import { formatDate } from "@/lib/format";

import {
  ArrowLeft,
  ArrowRight,
  BookOpen,
  UsersRound,
  Magnet,
  Compass,
  Award,
  Package,
  Settings2,
  Zap,
  Handshake,
  TrendingUp,
  Leaf,
  Database,
  Wallet,
  Layers3,
  Search,
  ListChecks,
  ShoppingCart,
  LogIn,
  Headphones,
  Heart,
  Share2,
  ClipboardCheck,
  Lightbulb,
  Target,
  History,
  CalendarDays,
  ArrowDownRight,
  ArrowUpRight,
  CheckCircle2,
  Sparkles,
} from "lucide-react";

import "./dimension.css";

const DIMENSION_ICONS: Record<string, typeof Compass> = {
  customer_journey: UsersRound,
  brand_magnetism: Magnet,
  channel_navigation: Compass,
  service_excellence: Award,
  product_evolution: Package,
  operational_efficiency: Settings2,
  organizational_agility: Zap,
  collaborative_synergy: Handshake,
  value_creation_engine: TrendingUp,
  sustainable_future: Leaf,
  data_intelligence: Database,
  financial_imperative: Wallet,
};

const ASPECT_ICONS: Record<string, typeof Compass> = {
  "Awareness and Discovery": Search,
  "Evaluation and Consideration": ListChecks,
  "Purchase and Acquisition": ShoppingCart,
  "Onboarding and Usage": LogIn,
  "Support and Service": Headphones,
  "Retention and Loyalty": Heart,
  "Advocacy and Referral": Share2,
};

type State =
  | { kind: "loading" }
  | { kind: "error"; message: string; notFound: boolean }
  | { kind: "ready"; detail: DimensionDetailOut };

/** One dimension: the book's description and fixed next steps as written, the
 * organisation's readiness score for it and the selected idea's score for it, kept apart,
 * each with its target, gap and earlier scores. Everything shown comes from the API. */
export function DimensionPage({ dimensionKey }: { dimensionKey: string }) {
  const { me } = useMe();
  const activeOrgId = me.active_organisation_id;
  const params = useSearchParams();
  const router = useRouter();
  const ideaId = params.get("idea");
  const [state, setState] = useState<State>({ kind: "loading" });
  const loadedFor = useRef(activeOrgId);

  useEffect(() => {
    let cancelled = false;
    // After a switch of organisation the idea in the address belongs to the other one:
    // show this organisation's own, and drop it from the address.
    const switched = loadedFor.current !== activeOrgId;
    loadedFor.current = activeOrgId;
    if (switched && ideaId) {
      router.replace(dimensionHref(dimensionKey));
      return;
    }
    setState({ kind: "loading" });
    getDimension(dimensionKey, ideaId)
      .then((detail) => {
        if (!cancelled) setState({ kind: "ready", detail });
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setState({
            kind: "error",
            message: err instanceof ApiError ? err.message : "Something went wrong.",
            notFound: err instanceof ApiError && err.status === 404,
          });
        }
      });
    return () => {
      cancelled = true;
    };
  }, [dimensionKey, ideaId, activeOrgId, router]);

  if (state.kind === "loading") return <Loading>Loading the dimension...</Loading>;
  if (state.kind === "error") {
    return (
      <div className="space-y-4">
        <Alert tone="error">
          {state.notFound ? "This dimension or idea could not be found." : state.message}
        </Alert>
        <Link href="/dashboard" className={buttonClass("secondary", "sm")}>
          Back to the dashboard
        </Link>
      </div>
    );
  }

  const { detail } = state;
  const selected = detail.iq?.idea_id ?? ideaId;
  const DimensionIcon = DIMENSION_ICONS[detail.key] ?? Compass;

  return (
  <div className="iv-dimension-page">

    {/* Dimension navigation */}

    <nav
      aria-label="Dimensions"
      className="iv-dimension-navigation"
    >
      <Link
        href="/dashboard"
        className="iv-dimension-nav-link"
      >
        <ArrowLeft size={17} aria-hidden="true" />
        Dashboard
      </Link>

      <div className="iv-dimension-nav-actions">
        {detail.previous && (
          <Link
            href={dimensionHref(detail.previous.key, selected)}
            className="iv-dimension-nav-link"
          >
            <ArrowLeft size={16} aria-hidden="true" />
            {detail.previous.name}
          </Link>
        )}

        {detail.next && (
          <Link
            href={dimensionHref(detail.next.key, selected)}
            className="iv-dimension-nav-link iv-dimension-nav-next"
          >
            {detail.next.name}
            <ArrowRight size={16} aria-hidden="true" />
          </Link>
        )}
      </div>
    </nav>

    {/* Premium dimension hero */}

    <header className="iv-dimension-hero">
      <div className="iv-dimension-hero-content">
        <div className="iv-dimension-category">
          <Layers3 size={16} aria-hidden="true" />
          {detail.category.name}
        </div>

        <h1>
          {detail.order}. {detail.name}
        </h1>

        <div className="iv-dimension-position">
          <span>
            Dimension {String(detail.order).padStart(2, "0")} of 12
          </span>

          <div
            className="iv-dimension-position-track"
            aria-hidden="true"
          >
            {Array.from({ length: 12 }, (_, index) => (
              <span
                key={index}
                className={
                  index + 1 === detail.order
                    ? "is-active"
                    : undefined
                }
              />
            ))}
          </div>
        </div>
      </div>

      <div
        className="iv-dimension-visual"
        aria-hidden="true"
      >
        <div className="iv-dimension-orbit" />

        <div className="iv-dimension-orbit-secondary" />

        <div className="iv-dimension-hero-icon">
          <DimensionIcon
            size={53}
            strokeWidth={1.5}
          />
        </div>
      </div>
    </header>

    {/* About this dimension */}

    <Card className="iv-dimension-overview">
      <div className="iv-dimension-section-heading">
        <div className="iv-dimension-section-icon">
          <BookOpen
            size={24}
            strokeWidth={1.8}
            aria-hidden="true"
          />
        </div>

        <h2>About this dimension</h2>
      </div>

      <p className="iv-dimension-description">
        {detail.description}
      </p>

      {detail.sub_aspects.length > 0 && (
        <div className="iv-dimension-aspects">
          <h3>What it covers</h3>

          <ul className="iv-dimension-aspects-grid">
            {detail.sub_aspects.map((aspect) => {
              const AspectIcon =
                ASPECT_ICONS[aspect] ?? Layers3;

              return (
                <li
                  key={aspect}
                  className="iv-dimension-aspect"
                >
                  <span className="iv-dimension-aspect-icon">
                    <AspectIcon
                      size={20}
                      strokeWidth={1.8}
                      aria-hidden="true"
                    />
                  </span>

                  <span className="iv-dimension-aspect-name">
                    {aspect}
                  </span>
                </li>
              );
            })}
          </ul>
        </div>
      )}
    </Card>

      <div
        className={`grid grid-cols-1 items-start gap-6${me.ai_enabled ? " lg:grid-cols-2" : ""}`}
      >
        <ReadinessSide detail={detail} />
        {me.ai_enabled && (
          <IqSide
            detail={detail}
            onSelectIdea={(id) => router.replace(dimensionHref(detail.key, id))}
          />
        )}
      </div>

      <Card>
        <CardTitle>Next steps from the method</CardTitle>
        <CardDescription>
          The fixed guidance for this dimension from the 12 Dimensions of Innovation, as written.
        </CardDescription>
        <p className="mt-3 max-w-prose border-l-2 border-primary pl-4 text-sm text-neutral-800">
          {detail.next_steps}
        </p>
      </Card>

      {me.ai_enabled && (detail.readiness || detail.iq) && (
        <Card className="iv-dimension-advice">
          <DimensionPanelHeading
            title="AI advice"
            icon={Sparkles}
            description={`What the AI makes of ${detail.name}, kept apart from the method's own next steps above.`}
          />
          <div className="mt-4 space-y-4">
            {detail.readiness && (
              <DimensionAdvice
                adviceRef={{ kind: "readiness", assessmentId: detail.readiness.assessment_id }}
                dimensionKey={detail.key}
                heading="For the readiness result"
                resultHref={`/readiness/${detail.readiness.assessment_id}/result`}
              />
            )}
            {detail.iq && (
              <DimensionAdvice
                adviceRef={{
                  kind: "idea",
                  ideaId: detail.iq.idea_id,
                  assessmentId: detail.iq.assessment_id,
                }}
                dimensionKey={detail.key}
                heading={`For the idea "${detail.iq.idea_title}"`}
                resultHref={`/ideas/${detail.iq.idea_id}/assessments/${detail.iq.assessment_id}`}
              />
            )}
          </div>
        </Card>
      )}
    </div>
  );
}

function DimensionPanelHeading({
  title,
  description,
  icon: Icon,
  actions,
}: {
  title: string;
  description?: ReactNode;
  icon: typeof Compass;
  actions?: ReactNode;
}) {
  return (
    <div className="iv-dimension-panel-heading">
      <div className="iv-dimension-panel-identity">
        <div className="iv-dimension-section-icon">
          <Icon
            size={24}
            strokeWidth={1.8}
            aria-hidden="true"
          />
        </div>

        <div>
          <h2>{title}</h2>

          {description && <p>{description}</p>}
        </div>
      </div>

      {actions && (
        <div className="iv-dimension-panel-actions">
          {actions}
        </div>
      )}
    </div>
  );
}

function DimensionScoreGauge({
  score,
  maximum,
  label,
  children,
}: {
  score: number;
  maximum: number;
  label: string;
  children?: ReactNode;
}) {
  const percentage =
    maximum > 0
      ? Math.min(100, Math.max(0, (score / maximum) * 100))
      : 0;

  return (
    <div className="iv-dimension-score-panel">
      <div className="iv-dimension-score-gauge">
        <svg
          viewBox="0 0 140 140"
          className="iv-dimension-score-svg"
          aria-hidden="true"
        >
          <circle
            cx="70"
            cy="70"
            r="60"
            className="iv-dimension-gauge-track"
          />

          <circle
            cx="70"
            cy="70"
            r="60"
            pathLength="100"
            strokeDasharray={`${percentage} 100`}
            transform="rotate(-90 70 70)"
            className="iv-dimension-gauge-progress"
          />
        </svg>

        <div className="iv-dimension-gauge-center">
          <strong>{score}</strong>
          <span> / {maximum}</span>
        </div>
      </div>

      <div className="iv-dimension-score-content">
        <p className="iv-dimension-score-label">
          {label}
        </p>

        {children}
      </div>
    </div>
  );
}

function DimensionAssessmentEmpty({
  title,
  icon: Icon,
  description,
  href,
  actionLabel,
}: {
  title: string;
  icon: typeof Compass;
  description: ReactNode;
  href: string;
  actionLabel: string;
}) {
  return (
    <Card className="iv-dimension-assessment">
      <DimensionPanelHeading
        title={title}
        icon={Icon}
        actions={
          <span className="iv-dimension-assessment-status">
            <span />
            Not assessed
          </span>
        }
      />

      <div className="iv-dimension-empty">
        <div
          className="iv-dimension-empty-orbit"
          aria-hidden="true"
        >
          <div className="iv-dimension-empty-core">
            <Icon size={38} strokeWidth={1.5} />
          </div>
        </div>

        <p className="iv-dimension-empty-description">
          {description}
        </p>

        <Link
          href={href}
          className="iv-dimension-assessment-button"
        >
          {actionLabel}
          <ArrowRight size={17} aria-hidden="true" />
        </Link>
      </div>
    </Card>
  );
}

function TargetLine({
  target,
  gap,
}: {
  target: number | null;
  gap: number | null;
}) {
  return (
    <div className="iv-dimension-target">
      <div className="iv-dimension-target-value">
        <span>
          <Target size={17} aria-hidden="true" />
          Target score
        </span>

        {target !== null ? (
          <strong>{target}</strong>
        ) : (
          <Link
            href="/targets"
            className="iv-dimension-target-link"
          >
            Set a target
            <ArrowRight size={14} aria-hidden="true" />
          </Link>
        )}
      </div>

      {target === null ? (
        <div className="iv-dimension-gap is-empty">
          No target set.
        </div>
      ) : gap !== null ? (
        <div
          className={`iv-dimension-gap ${
            gap > 0
              ? "is-below"
              : gap < 0
                ? "is-above"
                : "is-met"
          }`}
        >
          {gap > 0 ? (
            <ArrowDownRight size={16} aria-hidden="true" />
          ) : gap < 0 ? (
            <ArrowUpRight size={16} aria-hidden="true" />
          ) : (
            <CheckCircle2 size={16} aria-hidden="true" />
          )}

          {gapWords(gap)}
        </div>
      ) : (
        <div className="iv-dimension-gap is-empty">
          Gap not available
        </div>
      )}
    </div>
  );
}

function Trend({
  points,
  hrefFor,
}: {
  points: TrendPointOut[];
  hrefFor: (id: string) => string;
}) {
  if (points.length < 2) return null;

  return (
    <div className="iv-dimension-trend">
      <div className="iv-dimension-subheading">
        <History size={19} aria-hidden="true" />
        <h3>Over time</h3>
      </div>

      <ul className="iv-dimension-trend-list">
        {points.map((point) => {
          const progress =
            point.maximum > 0
              ? Math.min(
                  100,
                  Math.max(
                    0,
                    (point.score / point.maximum) * 100,
                  ),
                )
              : 0;

          return (
            <li
              key={point.assessment_id}
              className="iv-dimension-trend-item"
            >
              <div className="iv-dimension-trend-date">
                <div className="iv-dimension-trend-icon">
                  <CalendarDays
                    size={18}
                    aria-hidden="true"
                  />
                </div>

                <div className="iv-dimension-trend-detail">
                  <Link
                    href={hrefFor(point.assessment_id)}
                    className="iv-dimension-trend-link"
                  >
                    {formatDate(point.at)}
                  </Link>

                  <svg
                    viewBox="0 0 100 5"
                    preserveAspectRatio="none"
                    className="iv-dimension-trend-progress"
                    aria-hidden="true"
                  >
                    <rect
                      x="0"
                      y="0"
                      width="100"
                      height="5"
                      rx="2.5"
                      fill="#e2e8f0"
                    />

                    <rect
                      x="0"
                      y="0"
                      width={progress}
                      height="5"
                      rx="2.5"
                      fill="#315674"
                      className="iv-dimension-trend-fill"
                    />
                  </svg>
                </div>
              </div>

              <div className="iv-dimension-trend-result">
                <span
                  className={`iv-dimension-trend-change ${
                    point.direction === "up"
                      ? "is-up"
                      : point.direction === "down"
                        ? "is-down"
                        : ""
                  }`}
                >
                  <Change
                    change={point.change}
                    direction={point.direction}
                  />
                </span>

                <div className="iv-dimension-trend-score">
                  <strong>{point.score}</strong>
                  <span> / {point.maximum}</span>
                </div>

                <ArrowUpRight
                  size={14}
                  className="iv-dimension-trend-arrow"
                  aria-hidden="true"
                />
              </div>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

function ReadinessSide({ detail }: { detail: DimensionDetailOut }) {
  const readiness = detail.readiness;
  if (!readiness) {
    return (
      <DimensionAssessmentEmpty
        title="Readiness"
        icon={ClipboardCheck}
        description={
          <>
            The organisation has no final readiness result yet.
            Once the team&apos;s answers are agreed, this
            dimension&apos;s score out of 25 appears here.
          </>
        }
        href="/readiness"
        actionLabel="Readiness assessments"
      />
    );
  }
  const labels = readiness.answer_scale.labels;
  return (
    <Card className="iv-dimension-assessment">
      <DimensionPanelHeading
        title="Readiness"
        icon={ClipboardCheck}
        description="The whole organisation, from the team's agreed answers."
        actions={
          readiness.priority_rank !== null ? (
            <Badge tone="amber">
              Priority {readiness.priority_rank}
            </Badge>
          ) : null
        }
      />
      <DimensionScoreGauge
        score={readiness.score}
        maximum={readiness.maximum}
        label="Readiness score"
      >
        <TargetLine
          target={readiness.target}
          gap={readiness.gap}
        />
      </DimensionScoreGauge>

      <div className="iv-dimension-answers">
        <div className="iv-dimension-subheading">
          <ClipboardCheck size={19} aria-hidden="true" />

          <h3>The agreed answers</h3>
        </div>

        <p className="iv-dimension-answer-scale">
          Assessment scale: {readiness.answer_scale.min}{" "}
          {labels[String(readiness.answer_scale.min)]}
          {" "}to {readiness.answer_scale.max}{" "}
          {labels[String(readiness.answer_scale.max)]}
        </p>

        <ol className="iv-dimension-answer-list">
          {readiness.questions.map((question, index) => (
            <li
              key={question.id}
              className="iv-dimension-answer-item"
            >
              <span
                className="iv-dimension-answer-number"
                aria-hidden="true"
              >
                {String(index + 1).padStart(2, "0")}
              </span>

              <span className="iv-dimension-answer-text">
                {question.text}
              </span>

              <span className="iv-dimension-answer-score">
                {question.answer ?? "–"}

                <small> / {readiness.answer_scale.max}</small>
              </span>
            </li>
          ))}
        </ol>
      </div>

      <Trend points={readiness.history} hrefFor={(id) => `/readiness/${id}/result`} />
      <p className="mt-4 text-xs text-neutral-500">
        <Link
          href={`/readiness/${readiness.assessment_id}/result`}
          className="font-medium text-primary hover:underline"
        >
          Result of {formatDate(readiness.finalised_at)}
        </Link>{" "}
        · question set version {readiness.question_set_version}
      </p>
    </Card>
  );
}

function IqSide({
  detail,
  onSelectIdea,
}: {
  detail: DimensionDetailOut;
  onSelectIdea: (ideaId: string) => void;
}) {
  const selectId = useId();
  const iq = detail.iq;
  if (!iq) {
    return (
      <DimensionAssessmentEmpty
        title="Idea score"
        icon={Lightbulb}
        description={
          <>
            No idea has confirmed scores yet. Once an
            idea&apos;s scores are confirmed, its score for
            this dimension out of 10 appears here.
          </>
        }
        href="/ideas"
        actionLabel="Ideas"
      />
    );
  }
  return (
    <Card className="iv-dimension-assessment">
      <DimensionPanelHeading
        title="Idea score"
        icon={Lightbulb}
        description={`"${iq.idea_title}", as confirmed by its owner.`}
        actions={
          <>
            {iq.priority_rank !== null && <Badge tone="amber">Priority {iq.priority_rank}</Badge>}
            {detail.ideas.length > 1 && (
              <>
                <label htmlFor={selectId} className="sr-only">
                  Idea
                </label>
                <select
                  id={selectId}
                  value={iq.idea_id}
                  onChange={(event) => onSelectIdea(event.target.value)}
                  className="iv-dimension-idea-select"
                >
                  {detail.ideas.map((idea) => (
                    <option key={idea.idea_id} value={idea.idea_id}>
                      {idea.title}
                    </option>
                  ))}
                </select>
              </>
            )}
          </>
        }
      />
      <DimensionScoreGauge
        score={iq.score}
        maximum={iq.maximum}
        label="Score for this idea"
      >
        <div className="iv-dimension-iq-level">
          <p>{iq.level.name}</p>
          <span>{iq.level.text}</span>
        </div>

        <TargetLine
          target={iq.target}
          gap={iq.gap}
        />
      </DimensionScoreGauge>

      {iq.rationale.length > 0 && (
        <div className="mt-5 rounded-md border border-neutral-200 bg-neutral-50 px-3.5 py-3 text-sm">
          <p className="font-medium text-neutral-900">
            The AI proposed {iq.proposed_score}
            {iq.changed ? `; the owner set ${iq.score}` : "; the owner kept it"}
          </p>
          <ul className="mt-1.5 list-disc space-y-1 pl-4 text-neutral-700">
            {iq.rationale.map((sentence, i) => (
              // Keyed by position: the list is fixed and two sentences may be equal.
              <li key={i}>{sentence}</li>
            ))}
          </ul>
        </div>
      )}
      {iq.note && (
        <div className="mt-3 rounded-md border border-neutral-200 px-3.5 py-3 text-sm">
          <p className="font-medium text-neutral-900">Owner&apos;s note</p>
          <p className="mt-1 whitespace-pre-line text-neutral-700">{iq.note}</p>
        </div>
      )}

      <Trend
        points={iq.history}
        hrefFor={(id) => `/ideas/${iq.idea_id}/assessments/${id}`}
      />
      <p className="mt-4 text-xs text-neutral-500">
        <Link
          href={`/ideas/${iq.idea_id}/assessments/${iq.assessment_id}`}
          className="font-medium text-primary hover:underline"
        >
          Assessment of {formatDate(iq.confirmed_at)}
        </Link>{" "}
        · question set version {iq.question_set_version}
      </p>
    </Card>
  );
}
