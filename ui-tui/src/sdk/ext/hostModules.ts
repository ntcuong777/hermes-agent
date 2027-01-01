/**
 * The modules of the TUI a slot copy may import, by id. A copy keeps upstream's own import lines; the build tool
 * (scripts/fork/tui-slot-build.mjs) rewrites each to a lookup of the id below: `react`, `ink` for the two packages,
 * and the path relative to ui-tui/src without extension for a repo module (`app/overlayStore`, `lib/rpc`, ...).
 * A slot's `host` list in slots.json names the ids it needs; an id missing here fails that extension's import with
 * a message naming it. Adding an id is a minor SDK change; removing or re-typing one is a breaking change.
 *
 * Stage 0 exposes the two packages only. Each stage adds the repo modules its copies import.
 */
import * as ink from '@hermes/ink'
import * as sharedFormat from '@hermes/shared/format' // fork: tui slot host modules (stage 6)
import * as fuzzy from '@hermes/shared/fuzzy' // fork: tui slot host modules (stage 3)
import * as gatewayCanonical from '@hermes/shared/gateway-canonical' // fork: tui slot host modules (stage 5)
import * as sharedGatewayEvents from '@hermes/shared/gateway-events' // fork: tui slot host modules (stage 6)
import * as gatewayTypes from '@hermes/shared/gateway-types' // fork: tui slot host modules (stage 5)
import * as interpolation from '@hermes/shared/interpolation' // fork: tui slot host modules (stage 5)
import * as slash from '@hermes/shared/slash' // fork: tui slot host modules (stage 2)
import * as sharedTextClip from '@hermes/shared/text-clip' // fork: tui slot host modules
import * as slashInput from '@hermes/shared/slash-input' // fork: tui slot host modules (stage 2)
import * as nanostoresReact from '@nanostores/react' // fork: tui slot host modules (stage 6)
import * as nanostores from 'nanostores' // fork: tui-keybinds stores the configured chords
import * as React from 'react'
import * as unicodeAnimations from 'unicode-animations' // fork: tui slot host modules (stage 6)

import * as agentRoster from '../../app/agentRoster.js' // fork: tui slot host modules (stage 5)
import * as backtrackStore from '../../app/backtrackStore.js' // fork: tui slot host modules (stage 5)
import * as createSlashHandler from '../../app/createSlashHandler.js' // fork: tui slot host modules (stage 5)
import * as delegationStore from '../../app/delegationStore.js' // fork: tui slot host modules (stage 6)
import * as inputSelectionStore from '../../app/inputSelectionStore.js' // fork: tui slot host modules (stage 5)
import * as interfaces from '../../app/interfaces.js' // fork: tui slot host modules (stage 6)
import * as keybinds from '../../app/keybinds.js' // fork: seam, tui-keybinds fills it
import * as overlayStore from '../../app/overlayStore.js' // fork: tui slot host modules (stage 3)
import * as pasteStore from '../../app/pasteStore.js' // fork: tui slot host modules (stage 5)
import * as queueSlash from '../../app/queueSlash.js' // fork: tui slot host modules (stage 5)
import * as promptSuggestionStore from '../../app/promptSuggestionStore.js'
import * as serverRequestStore from '../../app/serverRequestStore.js' // fork: tui slot host modules (stage 5)
import * as slashRegistry from '../../app/slash/registry.js' // fork: tui slot host modules (stage 5)
import * as slashTypes from '../../app/slash/types.js' // fork: tui slot host modules (stage 7)
import * as slashCatalog from '../../app/slashCatalog.js' // fork: tui-keybinds reads the catalog
import * as slashOffer from '../../app/slashOffer.js' // fork: tui slot host modules (submission isRegistrySlashCommand)
import * as submissionCore from '../../app/submissionCore.js' // fork: tui slot host modules (stage 5)
import * as submissionDestination from '../../app/submissionDestination.js' // fork: tui slot host modules (stage 5)
import * as turnController from '../../app/turnController.js' // fork: tui slot host modules (stage 5)
import * as turnStore from '../../app/turnStore.js' // fork: tui slot host modules (stage 6)
import * as uiStore from '../../app/uiStore.js' // fork: tui slot host modules (stage 2)
import * as userMessages from '../../app/userMessages.js' // fork: tui slot host modules (stage 5)
import * as modelPicker from '../../components/modelPicker.js' // fork: tui slot host modules (stage 3)
import * as overlayControls from '../../components/overlayControls.js' // fork: tui slot host modules (stage 3)
import * as overlayPrimitives from '../../components/overlayPrimitives.js' // fork: tui slot host modules (stage 3)
import * as approvalJobs from '../../lib/approvalJobs.js' // fork: tui slot host modules (approval prompt)
import * as textInputModule from '../../components/textInput.js' // fork: tui slot host modules (stage 3)
import * as configEnv from '../../config/env.js' // fork: tui slot host modules (stage 6)
import * as configTiming from '../../config/timing.js' // fork: tui slot host modules (stage 5)
import * as faces from '../../content/faces.js' // fork: tui slot host modules (stage 6)
import * as verbs from '../../content/verbs.js' // fork: tui slot host modules (stage 6)
import * as attachments2 from '../../domain/attachments.js' // fork: tui slot host modules (stage 5)
import * as composerHighlights from '../../domain/composerHighlights.js' // fork: tui slot host modules (stage 5)
import * as domainMessages from '../../domain/messages.js' // fork: tui slot host modules (stage 6)
import * as domainUsage from '../../domain/usage.js' // fork: tui slot host modules (statusRule PromptCacheState)
import * as domainViewport from '../../domain/viewport.js' // fork: tui slot host modules (stage 6)
import * as gatewayClient from '../../gatewayClient.js' // fork: tui slot host modules (stage 5)
import * as useCompletion from '../../hooks/useCompletion.js' // fork: tui slot host modules
import * as useInputHistory from '../../hooks/useInputHistory.js' // fork: tui slot host modules
import * as useQueue from '../../hooks/useQueue.js' // fork: tui slot host modules (stage 5)
import * as sessionDelete from '../../hooks/useSessionDelete.js' // fork: tui slot host modules (stage 3)
import * as i18nRuntime from '../../i18n/runtime.js' // fork: tui slot host modules (stage 2)
import * as useT from '../../i18n/useT.js' // fork: tui slot host modules (stage 3)
import * as clarifyMarkdown from '../../lib/clarifyMarkdown.js' // fork: tui slot host modules
import * as clipboard from '../../lib/clipboard.js' // fork: tui slot host modules (stage 5)
import * as inputMetrics from '../../lib/inputMetrics.js' // fork: tui slot host modules (stage 5)
import * as platform from '../../lib/platform.js' // fork: tui slot host modules (stage 5)
import * as precisionWheel from '../../lib/precisionWheel.js' // fork: tui slot host modules (stage 5)
import * as rpc from '../../lib/rpc.js' // fork: tui slot host modules (stage 3)
import * as subagentTree from '../../lib/subagentTree.js' // fork: tui slot host modules (stage 6)
import * as termux from '../../lib/termux.js' // fork: tui slot host modules (stage 5)
import * as libText from '../../lib/text.js' // fork: tui slot host modules (stage 4)
import * as viewportStore from '../../lib/viewportStore.js' // fork: tui slot host modules (stage 6)
import * as wheelAccel from '../../lib/wheelAccel.js' // fork: tui slot host modules (stage 5)
import * as sdkHost from '../../sdk/host.js' // fork: tui slot host modules (stage 5)
import * as sdkRegistry from '../../sdk/registry.js' // fork: tui-keybinds defines the choices widget
import * as appTheme from '../../theme.js' // fork: tui slot host modules (stage 4)
import * as types from '../../types.js' // fork: tui slot host modules (stage 4)

export const HOST_MODULES: Readonly<Record<string, unknown>> = Object.freeze({
  ink,
  react: React,
  'shared/slash': slash,
  'shared/slash-input': slashInput,
  'app/uiStore': uiStore,
  'i18n/runtime': i18nRuntime,
  'shared/fuzzy': fuzzy,
  'app/overlayStore': overlayStore,
  'hooks/useSessionDelete': sessionDelete,
  'i18n/useT': useT,
  'lib/rpc': rpc,
  'components/modelPicker': modelPicker,
  'components/overlayControls': overlayControls,
  'components/overlayPrimitives': overlayPrimitives,
  'lib/approvalJobs': approvalJobs,
  'components/textInput': textInputModule,
  'lib/text': libText,
  appTheme: appTheme,
  types: types,
  'app/delegationStore': delegationStore,
  'app/interfaces': interfaces,
  'app/turnStore': turnStore,
  'config/env': configEnv,
  'content/faces': faces,
  'content/verbs': verbs,
  'domain/messages': domainMessages,
  'domain/usage': domainUsage,
  'domain/viewport': domainViewport,
  'lib/subagentTree': subagentTree,
  'lib/viewportStore': viewportStore,
  'shared/format': sharedFormat,
  'shared/gateway-events': sharedGatewayEvents,
  'pkg/@nanostores/react': nanostoresReact,
  'pkg/unicode-animations': unicodeAnimations,
  'domain/composerHighlights': composerHighlights,
  'lib/inputMetrics': inputMetrics,
  'lib/platform': platform,
  'lib/termux': termux,
  'app/inputSelectionStore': inputSelectionStore,
  'lib/clipboard': clipboard,
  'config/timing': configTiming,
  'lib/precisionWheel': precisionWheel,
  'lib/wheelAccel': wheelAccel,
  'sdk/host': sdkHost,
  'app/agentRoster': agentRoster,
  'app/backtrackStore': backtrackStore,
  'app/keybinds': keybinds,
  'app/slashCatalog': slashCatalog,
  'app/slashOffer': slashOffer,
  'sdk/registry': sdkRegistry,
  'pkg/nanostores': nanostores,
  'app/pasteStore': pasteStore,
  'app/promptSuggestionStore': promptSuggestionStore,
  'app/serverRequestStore': serverRequestStore,
  'app/turnController': turnController,
  'shared/gateway-canonical': gatewayCanonical,
  'shared/gateway-types': gatewayTypes,
  'gatewayClient': gatewayClient,
  'domain/attachments': attachments2,
  'shared/text-clip': sharedTextClip,
  'hooks/useCompletion': useCompletion,
  'hooks/useInputHistory': useInputHistory,
  'lib/clarifyMarkdown': clarifyMarkdown,
  'hooks/useQueue': useQueue,
  'app/submissionDestination': submissionDestination,
  'app/createSlashHandler': createSlashHandler,
  'app/queueSlash': queueSlash,
  'app/slash/registry': slashRegistry,
  'app/slash/types': slashTypes,
  'app/submissionCore': submissionCore,
  'app/userMessages': userMessages,
  'shared/interpolation': interpolation
})
