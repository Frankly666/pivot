/* Verbatim DemoDict from apps/web/features/landing/i18n/types.ts:108-206. */
type DemoWorkflow<S extends string> = { project: string; statuses: Record<S, string>; cards: Record<string, string>; focus: { title: string; description: string; label: string } };

export type DemoDict = {
  app: {
    spaces: { inbox: string; work: string; team: string; chat: string; autopilots: string };
    views: string;
    projects: string;
    myIssues: string;
    myAgents: string;
    allIssues: string;
    allViews: string;
    /** `{count}` is the number of projects. */
    allProjects: string;
    unassigned: string;
    priority: { none: string; urgent: string; high: string; medium: string; low: string };
    activity: string;
    leaveComment: string;
    created: string;
    /** `{from}` and `{to}` are status names. */
    statusChanged: string;
    handedTo: string;
    startedRun: string;
    memberNoRun: string;
    /** `{name}` is an agent's name. */
    isWorking: string;
    /** `{count}` is the number of agents. */
    agentsWorking: string;
    working: string;
    online: string;
    inProgress: string;
    /** `{count}` is the number of minutes, hours or days. */
    ago: { now: string; minutes: string; hours: string; days: string };
  };
  hero: {
    ship: DemoWorkflow<"spec" | "build" | "review" | "approve" | "shipped"> & {
      plan: { comment: string; title: string; items: string[] };
      built: { comment: string; pr: string };
      tested: string;
      approved: string;
    };
    checks: DemoWorkflow<"scheduled" | "investigate" | "fix" | "review" | "merged"> & {
      /** The autopilot that files the nightly check issue. */
      autopilot: string;
      scan: { comment: string; title: string; aside: string; bars: string[] };
      fixed: { comment: string; pr: string };
      approved: string;
    };
    triage: DemoWorkflow<"inbox" | "repro" | "fix" | "reply" | "resolved"> & {
      /** The autopilot that files the issue. */
      autopilot: string;
      grouped: { comment: string; quotes: string[] };
      reproduced: string;
      fixed: { comment: string; pr: string };
      replied: string;
    };
    /** The fourth project in the side panel, which no workflow plays. */
    otherProject: string;
    blocks: {
      /** `{count}` is the number of steps. */
      steps: string;
      checks: { build: string; lint: string };
      /** `{count}` is the number of tests. */
      tests: string;
      load: { title: string; served: string; limit: string };
      exportTime: { title: string; aside: string; timeout: string };
      reports: { title: string; merged: string };
      sent: string;
    };
  };
  features: {
    runtimes: {
      title: string;
      machines: string;
      cloud: string;
      server: string;
      laptop: string;
      thisDevice: string;
      sandboxes: string;
    };
    workflow: {
      breadcrumb: string;
      onEnter: string;
      next: string;
      instructions: string;
      instructionsBody: string;
      finalStep: string;
    };
    chat: {
      channels: string;
      apps: string;
      /** The message reads `{before} @Backend Agent {after}`. */
      ask: { before: string; after: string };
      reply: string;
      issue: string;
      /** `{channel}` is the channel's name. */
      composer: string;
    };
    autopilots: { title: string; name: string; agent: string; nextRun: string; rows: { name: string; next: string }[] };
    skills: { title: string; name: string; usedBy: string; rows: string[] };
  };
};
