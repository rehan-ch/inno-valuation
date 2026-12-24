"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";

import { useMe } from "@/components/app/me-context";
import { gapWords } from "@/components/compass/Compass";
import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { Card, PageHeader } from "@/components/ui/Card";
import { TextField } from "@/components/ui/fields";
import { Loading } from "@/components/ui/Loading";
import { Table, Td, Th } from "@/components/ui/Table";
import { ApiError } from "@/lib/api/client";
import { dimensionHref, getDashboard } from "@/lib/api/insights";
import { getTargets, getTargetsHistory, setTargets } from "@/lib/api/targets";
import type {
  CompassOut,
  DashboardOut,
  TargetScaleOut,
  TargetsChangeOut,
  TargetsOut,
} from "@/lib/api/types";
import {
  Target,
  Layers3,
  CheckCircle2,
  History,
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
  ArrowUpRight,
  ArrowDownRight,
  Info,
  Save,
  RotateCcw,
  LoaderCircle,
  Clock3,
  ShieldCheck,
} from "lucide-react";

import "./targets.css";
import { formatDateTime } from "@/lib/format";
import { useSubmit } from "@/lib/forms";

type State =
  | { kind: "loading" }
  | { kind: "error"; message: string }
  | { kind: "ready"; targets: TargetsOut; history: TargetsChangeOut[]; dashboard: DashboardOut };

/** Why a typed target is not allowed, or undefined when it is. Blank means no target.
 * The range is the scale's own, sent by the server. */
export function targetError(value: string, scale: Pick<TargetScaleOut, "minimum" | "maximum">): string | undefined {
  const text = value.trim();
  if (!text) return undefined;
  if (!/^\d+$/.test(text)) return "A whole number.";
  const number = Number(text);
  if (number < scale.minimum || number > scale.maximum) {
    return `From ${scale.minimum} to ${scale.maximum}.`;
  }
  return undefined;
}

const SCALE_WORDS = { readiness: "Readiness", iq: "Idea (IQ)" } as const;

const DIMENSION_ICONS: Record<string, typeof Target> = {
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

/** The scores the organisation wants to reach, per dimension, on each of the two scales
 * (P5.06). A target changes no score. The gap shown is the server's: target minus the
 * current score. */
export function TargetsPage() {
  const { me } = useMe();
  const activeOrgId = me.active_organisation_id;
  const [state, setState] = useState<State>({ kind: "loading" });
  const [notice, setNotice] = useState<string | null>(null);
  // The organisation the page is showing, so a save that finishes after a switch is dropped.
  const showing = useRef(activeOrgId);

  useEffect(() => {
    if (!activeOrgId) return;
    let cancelled = false;
    showing.current = activeOrgId;
    async function load() {
      setState({ kind: "loading" });
      setNotice(null);
      try {
        const [targets, history, dashboard] = await Promise.all([
          getTargets(),
          getTargetsHistory(),
          getDashboard(),
        ]);
        if (!cancelled) setState({ kind: "ready", targets, history, dashboard });
      } catch (err) {
        if (!cancelled) {
          setState({
            kind: "error",
            message: err instanceof ApiError ? err.message : "Something went wrong.",
          });
        }
      }
    }
    void load();
    return () => {
      cancelled = true;
    };
  }, [activeOrgId]);

  if (!activeOrgId) {
    return (
      <div className="space-y-4">
        <PageHeader title="Targets" />
        <Alert tone="info">
          Choose an organisation in the switcher above, or{" "}
          <Link href="/organisations/new" className="font-medium text-primary hover:underline">
            create one
          </Link>
          .
        </Alert>
      </div>
    );
  }
  if (state.kind === "loading") return <Loading>Loading the targets...</Loading>;
  if (state.kind === "error") return <Alert tone="error">{state.message}</Alert>;

  const { targets, dashboard, history: allHistory } = state;
  // Idea targets are hidden without the AI, and so are their earlier changes.
  const history = me.ai_enabled ? allHistory : allHistory.filter((c) => c.scale !== "iq");
  const names = new Map(targets.readiness.targets.map((t) => [t.key, t.name]));

  const totalDimensions = targets.readiness.targets.length;

  const configuredTargets = targets.readiness.targets.filter(
    (target) => target.target !== null,
  ).length;

  const coverage = totalDimensions
    ? Math.round((configuredTargets / totalDimensions) * 100)
    : 0;

  /** After a save: the new targets, and the gaps and history the server now reports. */
  async function saved(next: TargetsOut, message: string) {
    const savedFor = activeOrgId;
    const [freshHistory, freshDashboard] = await Promise.all([
      getTargetsHistory().catch(() => allHistory),
      getDashboard(dashboard.iq?.idea_id).catch(() => dashboard),
    ]);
    if (showing.current !== savedFor) return;
    setState({ kind: "ready", targets: next, history: freshHistory, dashboard: freshDashboard });
    setNotice(message);
  }

  return (
  <div className="iv-targets-page">

    <header className="iv-targets-hero">
      <div className="iv-targets-hero-content">
        <div className="iv-targets-eyebrow">
          <Target size={16} aria-hidden="true" />
          STRATEGIC PERFORMANCE
        </div>

        <h1>
          Targets<span>.</span>
        </h1>

        <p className="iv-targets-hero-description">
          Define your next milestone. Set meaningful goals across
          your organisation and identify the gap between current
          performance and your strategic ambitions.
        </p>

        <p className="iv-targets-hero-note">
          Targets never change your assessment scores.
        </p>
      </div>

      <div className="iv-targets-orbit">
        <div
          className="iv-targets-ring"
          style={{
            background: `conic-gradient(
              #dfb86f ${coverage}%,
              #2a3d54 ${coverage}%
            )`,
          }}
        >
          <div className="iv-targets-ring-inner">
            <Target size={21} aria-hidden="true" />

            <strong>
              {configuredTargets}
              <span>/{totalDimensions}</span>
            </strong>

            <small>Readiness targets set</small>
          </div>
        </div>
      </div>
    </header>

    <div className="iv-targets-metrics">
      {[
        {
          icon: Layers3,
          label: "Readiness dimensions",
          value: totalDimensions,
          hint: "Organisation-wide dimensions",
        },
        {
          icon: CheckCircle2,
          label: "Readiness targets set",
          value: configuredTargets,
          hint: `${coverage}% coverage`,
        },
        {
          icon: History,
          label: "Target changes",
          value: history.length,
          hint: "Recorded changes",
        },
      ].map(({ icon: Icon, label, value, hint }) => (
        <div className="iv-targets-metric" key={label}>
          <div className="iv-targets-metric-icon">
            <Icon size={22} strokeWidth={1.8} aria-hidden="true" />
          </div>

          <div>
            <p>{label}</p>
            <strong>{value}</strong>
            <small>{hint}</small>
          </div>
        </div>
      ))}
    </div>
      {notice && <Alert tone="success">{notice}</Alert>}
      {!targets.can_change && (
        <Alert tone="info">Owners and admins set the targets. You can see them here.</Alert>
      )}

      <div
        className={`grid grid-cols-1 items-start gap-6${me.ai_enabled ? " xl:grid-cols-2" : ""}`}
      >
        <ScaleForm
          key={`readiness-${targets.readiness.set_at ?? "none"}`}
          title="Readiness targets"
          description={`For the whole organisation. Each dimension scores ${targets.readiness.minimum} to ${targets.readiness.maximum}.`}
          scale={targets.readiness}
          canChange={targets.can_change}
          compass={dashboard.readiness?.compass ?? null}
          currentLabel="Latest result"
          emptyCurrent="No final readiness result yet."
          onSaved={(next) => saved(next, "Readiness targets saved.")}
        />
        {me.ai_enabled && (
          <ScaleForm
            key={`iq-${targets.iq.set_at ?? "none"}`}
            title="Idea targets"
            description={`What you want every idea to reach. Each dimension scores ${targets.iq.minimum} to ${targets.iq.maximum}.${
              dashboard.iq ? ` Shown against "${dashboard.iq.idea_title}", the idea scored last.` : ""
            }`}
            scale={targets.iq}
            canChange={targets.can_change}
            compass={dashboard.iq?.compass ?? null}
            currentLabel="Latest idea"
            emptyCurrent="No idea has confirmed scores yet."
            onSaved={(next) => saved(next, "Idea targets saved.")}
          />
        )}
      </div>

      <Card className="iv-targets-history">
        {/* History header */}

        <div className="iv-targets-scale-header">
          <div className="iv-targets-scale-heading">
            <div className="iv-targets-scale-icon">
              <History
                size={25}
                strokeWidth={1.8}
                aria-hidden="true"
              />
            </div>

            <div>
              <h2>Earlier targets</h2>
              <p>Every change is kept, newest first.</p>
            </div>
          </div>

          <div className="iv-targets-range-badge">
            <History size={15} aria-hidden="true" />

            {history.length}{" "}
            {history.length === 1 ? "record" : "records"}
          </div>
        </div>

        {history.length === 0 ? (
          /* Premium empty state */

          <div className="iv-targets-history-empty">
            <div className="iv-targets-empty-orbit">
              <div className="iv-targets-empty-core">
                <History
                  size={37}
                  strokeWidth={1.5}
                  aria-hidden="true"
                />

                <span className="iv-targets-empty-accent">
                  <ShieldCheck size={18} aria-hidden="true" />
                </span>
              </div>
            </div>

            <h3>No targets have been set yet.</h3>

            <p>
              Your target history will appear here once the first
              set of targets has been saved.
            </p>
          </div>
        ) : (
          /* Chronological target history */

          <ol className="iv-targets-timeline">
            {history.map((change, index) => (
              <li
                key={change.id}
                className="iv-targets-timeline-item"
              >
                <div className="iv-targets-timeline-marker">
                  {index === 0 ? (
                    <Target size={19} aria-hidden="true" />
                  ) : (
                    <History size={19} aria-hidden="true" />
                  )}
                </div>

                <article className="iv-targets-timeline-card">
                  <header className="iv-targets-timeline-header">
                    <div>
                      <div className="iv-targets-timeline-title">
                        <h3>{SCALE_WORDS[change.scale]} targets</h3>

                        {index === 0 && (
                          <span className="iv-targets-latest-badge">
                            Latest change
                          </span>
                        )}
                      </div>

                      <div className="iv-targets-timeline-meta">
                        <span>
                          <UsersRound size={13} aria-hidden="true" />
                          {change.set_by_name ?? "Someone who has left"}
                        </span>

                        <span>
                          <Clock3 size={13} aria-hidden="true" />
                          {formatDateTime(change.set_at)}
                        </span>
                      </div>
                    </div>
                  </header>

                  <div className="iv-targets-timeline-details">
                    <p>Targets after the change</p>

                    <div className="iv-targets-history-summary">
                      {describeTargets(change, names)}
                    </div>
                  </div>
                </article>
              </li>
            ))}
          </ol>
        )}
      </Card>
    </div>
  );
}

/** "Customer Journey 20, Data Intelligence 25", or that every target was removed. */
export function describeTargets(change: TargetsChangeOut, names: Map<string, string>): string {
  const entries = Object.entries(change.targets);
  if (entries.length === 0) return "Every target removed.";
  return entries.map(([key, value]) => `${names.get(key) ?? key} ${value}`).join(", ");
}

function ScaleForm({
  title,
  description,
  scale,
  canChange,
  compass,
  currentLabel,
  emptyCurrent,
  onSaved,
}: {
  title: string;
  description: string;
  scale: TargetScaleOut;
  canChange: boolean;
  compass: CompassOut | null;
  currentLabel: string;
  emptyCurrent: string;
  onSaved: (next: TargetsOut) => Promise<void>;
}) {
  const initial = Object.fromEntries(
    scale.targets.map((t) => [t.key, t.target === null ? "" : String(t.target)]),
  );
  const [values, setValues] = useState<Record<string, string>>(initial);
  const { busy, error, run } = useSubmit();
  const errors = Object.fromEntries(
    scale.targets.map((t) => [t.key, targetError(values[t.key] ?? "", scale)]),
  );
  const invalid = Object.values(errors).some(Boolean);
  // Compared as numbers, so "08" is not a change from 8.
  const asTarget = (text: string) => (text.trim() === "" ? null : Number(text));
  const changedCount = scale.targets.filter(
  (t) =>
    asTarget(values[t.key] ?? "") !==
    asTarget(initial[t.key] ?? ""),
).length;

const dirty = changedCount > 0;
  const current = new Map(compass?.segments.map((s) => [s.key, s]) ?? []);
  const lastChanged = scale.set_at
    ? `Last changed ${formatDateTime(scale.set_at)}${scale.set_by_name ? ` by ${scale.set_by_name}` : ""}.`
    : "No targets set yet.";

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (invalid) return;
    await run(async () => {
      const targets: Record<string, number | null> = {};
      for (const t of scale.targets) {
        const text = (values[t.key] ?? "").trim();
        targets[t.key] = text ? Number(text) : null;
      }
      await onSaved(await setTargets(scale.scale, targets));
    });
  }

  return (
    <Card className="iv-targets-scale">
      <form
        onSubmit={(event) => void submit(event)}
        noValidate
      >
        {/* Section header */}

        <div className="iv-targets-scale-header">
          <div className="iv-targets-scale-heading">
            <div className="iv-targets-scale-icon">
              <Target
                size={25}
                strokeWidth={1.8}
                aria-hidden="true"
              />
            </div>

            <div>
              <h2>{title}</h2>
              <p>{description}</p>
            </div>
          </div>

          <div className="iv-targets-range-badge">
            <Layers3 size={15} aria-hidden="true" />
            {scale.minimum}–{scale.maximum} points
          </div>
        </div>

        {error && (
          <div className="mt-4">
            <Alert tone="error">{error.message}</Alert>
          </div>
        )}

        {/* Performance table */}

        <div className="iv-targets-table">
          <Table
            caption={title}
            head={
              <>
                <Th>Dimension</Th>
                <Th>{currentLabel}</Th>
                <Th>Target</Th>
                <Th>Performance gap</Th>
              </>
            }
          >
            {scale.targets.map((target) => {
              const segment = current.get(target.key);

              const Icon =
                DIMENSION_ICONS[target.key] ?? Layers3;

              const gap = segment?.gap ?? null;

              const scoreProgress =
                segment && segment.maximum > 0
                  ? Math.min(
                      100,
                      Math.max(
                        0,
                        (segment.score / segment.maximum) * 100,
                      ),
                    )
                  : 0;

              return (
                <tr
                  key={target.key}
                  className="iv-targets-table-row"
                >
                  {/* Dimension */}

                  <Td>
                    <Link
                      href={dimensionHref(target.key)}
                      className="iv-targets-dimension"
                    >
                      <span className="iv-targets-dimension-icon">
                        <Icon
                          size={20}
                          strokeWidth={1.8}
                          aria-hidden="true"
                        />
                      </span>

                      <span className="iv-targets-dimension-name">
                        {target.name}
                      </span>

                      <ArrowUpRight
                        size={14}
                        className="iv-targets-dimension-arrow"
                        aria-hidden="true"
                      />
                    </Link>
                  </Td>

                  {/* Current assessment score */}

                  <Td>
                    {segment ? (
                      <div className="iv-targets-score">
                        <div className="iv-targets-score-value">
                          <strong>{segment.score}</strong>
                          <span> / {segment.maximum}</span>
                        </div>

                        <div
                          className="iv-targets-score-track"
                          aria-hidden="true"
                        >
                          <div
                            className="iv-targets-score-fill"
                            style={{
                              width: `${scoreProgress}%`,
                            }}
                          />
                        </div>
                      </div>
                    ) : (
                      <span className="iv-targets-no-result">
                        Not assessed
                      </span>
                    )}
                  </Td>

                  {/* Target input */}

                  <Td>
                    {canChange ? (
                      <div className="iv-targets-input">
                        <TextField
                          label={`Target for ${target.name}`}
                          labelHidden
                          compact
                          inputMode="numeric"
                          placeholder="–"
                          value={values[target.key] ?? ""}
                          error={errors[target.key]}
                          onChange={(event) =>
                            setValues((previous) => ({
                              ...previous,
                              [target.key]: event.target.value,
                            }))
                          }
                        />
                      </div>
                    ) : (
                      <span className="iv-targets-readonly">
                        {target.target ?? "–"}
                      </span>
                    )}
                  </Td>

                  {/* Performance gap */}

                  <Td>
                    {gap !== null ? (
                      <span
                        className={`iv-targets-gap ${
                          gap > 0
                            ? "iv-targets-gap-below"
                            : gap < 0
                              ? "iv-targets-gap-above"
                              : "iv-targets-gap-met"
                        }`}
                      >
                        {gap > 0 ? (
                          <ArrowDownRight
                            size={15}
                            aria-hidden="true"
                          />
                        ) : gap < 0 ? (
                          <ArrowUpRight
                            size={15}
                            aria-hidden="true"
                          />
                        ) : (
                          <CheckCircle2
                            size={15}
                            aria-hidden="true"
                          />
                        )}

                        {gapWords(gap)}
                      </span>
                    ) : (
                      <span className="iv-targets-gap iv-targets-gap-empty">
                        —
                      </span>
                    )}
                  </Td>
                </tr>
              );
            })}
          </Table>
        </div>

        {!compass && (
          <div className="iv-targets-assessment-note">
            <Info size={16} aria-hidden="true" />

            <span>{emptyCurrent}</span>
          </div>
        )}

        {/* Save controls, or only the last change for people who cannot edit */}

        {canChange ? (
          <div className="iv-targets-save-panel">
            <div className="iv-targets-save-top">
              <div className="iv-targets-save-heading">
                <div className="iv-targets-save-icon">
                  <Save size={23} aria-hidden="true" />
                </div>

                <div>
                  <h3>Target changes</h3>

                  <p aria-live="polite">
                    {busy
                      ? "Saving your targets..."
                      : dirty
                        ? `${changedCount} unsaved ${
                            changedCount === 1 ? "change" : "changes"
                          }`
                        : "No unsaved changes"}
                  </p>
                </div>
              </div>

              <span
                className={`iv-targets-save-status ${
                  busy
                    ? "is-saving"
                    : invalid
                      ? "is-invalid"
                      : dirty
                        ? "is-unsaved"
                        : "is-current"
                }`}
              >
                <span className="iv-targets-status-dot" />

                {busy
                  ? "Saving"
                  : invalid
                    ? "Review inputs"
                    : dirty
                      ? "Unsaved"
                      : "Up to date"}
              </span>
            </div>

            <div className="iv-targets-save-bottom">
              <div className="iv-targets-save-description">
                <p>
                  <Clock3 size={14} aria-hidden="true" />

                  <span>{lastChanged}</span>
                </p>

                <small>
                  Leave a target empty to remove it. Performance gaps
                  update when you save.
                </small>
              </div>

              <div className="iv-targets-save-actions">
                {dirty && (
                  <Button
                    type="button"
                    variant="secondary"
                    className="iv-targets-reset-button"
                    disabled={busy}
                    onClick={() => setValues(initial)}
                  >
                    <RotateCcw size={16} aria-hidden="true" />
                    Reset changes
                  </Button>
                )}

                <Button
                  type="submit"
                  className="iv-targets-save-button"
                  busy={busy}
                  disabled={!dirty || invalid}
                >
                  {busy ? (
                    <LoaderCircle
                      size={18}
                      className="iv-targets-save-spinner"
                      aria-hidden="true"
                    />
                  ) : (
                    <Save size={18} aria-hidden="true" />
                  )}

                  {busy ? "Saving targets..." : "Save targets"}
                </Button>
              </div>
            </div>
          </div>
        ) : (
          <div className="iv-targets-assessment-note">
            <Clock3 size={16} aria-hidden="true" />

            <span>{lastChanged}</span>
          </div>
        )}
      </form>
    </Card>
  );
}
