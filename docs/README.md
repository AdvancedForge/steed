# Steed documentation

How to install, use and configure Steed, how agents work in it, and how it is
built. The [README](../README.md) is the short overview; the
[roadmap](../ROADMAP.md) says where things stand and what is next.

## [Installing Steed](install.md)

Installation, the desktop launcher, graphics and video codecs, Google sign-in and updating.

[Launch without a terminal](install.md#launch-without-a-terminal), [Graphics troubleshooting](install.md#graphics-troubleshooting), [Video codecs (H.264 and AAC) — optional](install.md#video-codecs-h264-and-aac--optional), [Engine & features (`steed:features`)](install.md#engine--features-steedfeatures), [Knowing about updates](install.md#knowing-about-updates), [Upgrading Qt WebEngine](install.md#upgrading-qt-webengine), [Google sign-in](install.md#google-sign-in).

## [Using Steed](using-steed.md)

Everyday browsing: the welcome tour, New Tab and bookmarks, tabs, profiles, passwords, cookies, downloads and the rest.

[Welcome, New Tab and bookmarks](using-steed.md#welcome-new-tab-and-bookmarks), [Usage](using-steed.md#usage), [Profiles and stored data](using-steed.md#profiles-and-stored-data), [Tabs and groups](using-steed.md#tabs-and-groups), [Cookies and global sharing](using-steed.md#cookies-and-global-sharing), [Downloads and ad blocking](using-steed.md#downloads-and-ad-blocking).

## [Containers](containers.md)

Tabs of one profile with their own sign-ins, like Firefox's Multi-Account Containers: two accounts on one site side by side.

[Using them](containers.md#using-them), [Making and managing them](containers.md#making-and-managing-them), [Always open a site in a container](containers.md#always-open-a-site-in-a-container), [Sessions](containers.md#sessions), [What works in a container](containers.md#what-works-in-a-container), [Memory](containers.md#memory), [Where it is kept](containers.md#where-it-is-kept).

## [Signing in to sites](sign-in.md)

Staying signed in after a restart, signing in with another site's account, passkeys and security keys: what works and what doesn't.

[Staying signed in after a restart](sign-in.md#staying-signed-in-after-a-restart), [Signing in with another site's account](sign-in.md#signing-in-with-another-sites-account), [Passkeys and security keys](sign-in.md#passkeys-and-security-keys).

## [Configuration](configuration.md)

Settings, `config.json` keys and where Steed keeps its data.

[Settings workspace](configuration.md#settings-workspace), [Internal pages and shared styling](configuration.md#internal-pages-and-shared-styling), [Configuration Options](configuration.md#configuration-options).

## [Sync, sessions and moving settings](sync-and-sessions.md)

Export and import a profile's settings in one file, named sessions of your windows, and sync between your computers through a folder you choose.

[Export and import settings](sync-and-sessions.md#export-and-import-settings), [Named sessions](sync-and-sessions.md#named-sessions), [Sync between computers](sync-and-sessions.md#sync-between-computers).

## [Design system](design-system.md)

Steed's design tokens (type, colour roles, shapes, depth, motion, density) and the shared components every Steed surface is built from.

[Type](design-system.md#type), [Colour roles](design-system.md#colour-roles), [Shapes](design-system.md#shapes), [Depth and materials](design-system.md#depth-and-materials), [Motion](design-system.md#motion), [Density](design-system.md#density), [Components](design-system.md#components), [Personality](design-system.md#personality), [Describe a look](design-system.md#describe-a-look).

## [Translation](translation.md)

Steed in another language: choosing it, how menus and pages are translated, adding a language or a string, and what is translated so far.

[Choosing the language](translation.md#choosing-the-language), [How it works](translation.md#how-it-works), [Adding a string](translation.md#adding-a-string), [Adding a language](translation.md#adding-a-language), [What is covered](translation.md#what-is-covered).

## [Accessibility](accessibility.md)

Using Steed from the keyboard alone, with Orca, with more contrast, less motion or larger text; how it is checked, and what is left.

[Keyboard](accessibility.md#keyboard), [Screen readers (Orca)](accessibility.md#screen-readers-orca), [Contrast, motion and text size](accessibility.md#contrast-motion-and-text-size), [How it is checked](accessibility.md#how-it-is-checked), [What is left](accessibility.md#what-is-left).

## [Agents in Steed](agents.md)

Any assistant you like: a model Steed runs itself, Codex, Claude Code, ACP agents, or any MCP client.

[Every assistant in one place](agents.md#every-assistant-in-one-place), [Cloud agents and chatbots with connectors](agents.md#cloud-agents-and-chatbots-with-connectors), [Any model, nothing else to install](agents.md#any-model-nothing-else-to-install), [Staying in charge](agents.md#staying-in-charge), [Replaying what an agent did](agents.md#replaying-what-an-agent-did), [Tools websites offer (WebMCP)](agents.md#tools-websites-offer-webmcp), [Daily browser access and permission diagnostics](agents.md#daily-browser-access-and-permission-diagnostics), [Unsafe automatic agent approval (YOLO mode)](agents.md#unsafe-automatic-agent-approval-yolo-mode), [External-agent conversation sidebar](agents.md#external-agent-conversation-sidebar), [HTTP connection](agents.md#http-connection), [Shared tools and permissions](agents.md#shared-tools-and-permissions), [What your agents did](agents.md#what-your-agents-did), [Steed's guide for agents](agents.md#steeds-guide-for-agents), [When the agent needs you](agents.md#when-the-agent-needs-you), [Watching and taking control](agents.md#watching-and-taking-control), [Continuing previous work](agents.md#continuing-previous-work), [Checking an archived app receipt](agents.md#checking-an-archived-app-receipt), [Results and connection limits](agents.md#results-and-connection-limits).

## [Quick job evaluation](quick-job-evaluation.md)

Measuring quick jobs (Find a page you saw, Organize tabs, watches…) on a model on this computer, Claude Code, Codex or your own command, with made-up tasks.

[Running it](quick-job-evaluation.md#running-it), [How each job is scored](quick-job-evaluation.md#how-each-job-is-scored), [Adding tasks](quick-job-evaluation.md#adding-tasks).

## [Agent task services](task-services.md)

How agent tasks, permissions, approvals, files, workers and app connections work inside Steed.

[Remembering agent approvals](task-services.md#remembering-agent-approvals), [Internal command API](task-services.md#internal-command-api), [Read-only page inspection](task-services.md#read-only-page-inspection), [Target-based link navigation](task-services.md#target-based-link-navigation), [Controlled edits and scrolling](task-services.md#controlled-edits-and-scrolling), [Explicit form submission](task-services.md#explicit-form-submission), [Bounded state waits](task-services.md#bounded-state-waits), [Scoped task downloads](task-services.md#scoped-task-downloads), [Retained task artifacts](task-services.md#retained-task-artifacts), [Persistent agent file library](task-services.md#persistent-agent-file-library), [Generated files and custom integration packages](task-services.md#generated-files-and-custom-integration-packages), [Running an agent-built local worker](task-services.md#running-an-agent-built-local-worker), [Worker dependency decision](task-services.md#worker-dependency-decision), [Agent-designed connector recipes](task-services.md#agent-designed-connector-recipes), [Agent-designed write boundary](task-services.md#agent-designed-write-boundary), [Reviewed API-version headers](task-services.md#reviewed-api-version-headers), [Reviewed identity-label alternatives](task-services.md#reviewed-identity-label-alternatives), [Sequential connector request plans](task-services.md#sequential-connector-request-plans), [Complex provider workflow decision](task-services.md#complex-provider-workflow-decision), [Shared Google registration decision](task-services.md#shared-google-registration-decision), [Browser-managed application operations](task-services.md#browser-managed-application-operations), [Clearing saved app results](task-services.md#clearing-saved-app-results), [Google app connections](task-services.md#google-app-connections), [Reviewed and direct document edits](task-services.md#reviewed-and-direct-document-edits), [Scoped task uploads](task-services.md#scoped-task-uploads), [Existing signed-in task profiles](task-services.md#existing-signed-in-task-profiles), [Grant enforcement and persistence](task-services.md#grant-enforcement-and-persistence), [Active-content networking audit](task-services.md#active-content-networking-audit), [Native networking prototype](task-services.md#native-networking-prototype), [Active-script engine decision](task-services.md#active-script-engine-decision), [Bounded engine feasibility assessment](task-services.md#bounded-engine-feasibility-assessment).

## [Connector setup](connector-setup.md)

The app connection profiles Steed ships (Todoist, GitHub, Asana, GitLab and more): what each can do, how to install one, and what a new one needs.

[Install flow](connector-setup.md#install-flow-always-user-owned), [Wider queue: assessed, not shipped](connector-setup.md#wider-queue-assessed-not-shipped), [Provider acceptance checklist](connector-setup.md#provider-acceptance-checklist).

## [Architecture](architecture.md)

How the code is laid out, engine and storage internals, current limitations and the planned architecture.

[Project Structure](architecture.md#project-structure), [Engine and storage internals](architecture.md#engine-and-storage-internals), [Current limitations](architecture.md#current-limitations), [Planned architecture](architecture.md#planned-architecture).

## [Development](development.md)

Checks to run, the verification record and references.

[Development checks](development.md#development-checks), [Verification record](development.md#verification-record), [References](development.md#references).

## Elsewhere

- [Release plan](history/RELEASE_PLAN.md): the road to a public release, on hold
  for now and kept with the history.
- [Security assessment](security-assessment.md): the agent threat model, what a
  review fixed and the known limitations.
- [Screenshots](screenshots/).
- [History](history/): what each round changed ([progress log](history/progress-log.md))
  and hand-off notes from earlier work, kept for reference.
