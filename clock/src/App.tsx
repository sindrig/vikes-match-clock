import { useEffect, useMemo, useState } from "react";
import { Button, ButtonGroup, Tooltip, Whisper } from "rsuite";
import CloseIcon from "@rsuite/icons/CloseOutline";
import { RingLoader } from "react-spinners";
import {
  useFirebaseReadStatus,
  useVenueMetadataStatus,
  useController,
  useMatch,
  useView,
  usePerimeter,
} from "./contexts/FirebaseStateContext";
import { useLocalState } from "./contexts/LocalStateContext";
import Controller from "./controller/Controller";
import ResyncNotice from "./controller/ResyncNotice";
import ReadNotice from "./controller/ReadNotice";
import MatchActions from "./controller/MatchActions";
import MatchCountdownDisplay from "./controller/MatchCountdownDisplay";
import HomeTeamQuickActions from "./controller/HomeTeamQuickActions";
import RefreshHandler from "./controller/RefreshHandler";
import { PlaybackAsset, useDeferredAsset } from "./controller/asset/Asset";
import PlaybackBar from "./controller/asset/queue/PlaybackBar";
import SubstitutionInfo from "./controller/asset/queue/SubstitutionInfo";
import GoalScorerDialog from "./controller/GoalScorerDialog";
import PerimeterControl from "./controller/PerimeterControl";

import ScoreBoard from "./screens/ScoreBoard";
import Idle from "./screens/Idle";
import MatchLifecycle from "./match/MatchLifecycle";

import { VIEWS, Sports, getBackground, DEFAULT_THEME } from "./constants";
import MatchController from "./match-controller/MatchController";
import useGlobalShortcuts from "./hooks/useGlobalShortcuts";
import useNightBlackout from "./hooks/useNightBlackout";
import { useThemeCssVars, resolveTheme } from "./hooks/useThemeCssVars";
import { DisplayDiagnosticsProvider } from "./contexts/DisplayDiagnosticsContext";
import assetTypes from "./controller/asset/AssetTypes";
import { isVideoUrl, resolveGoalBackground } from "./utils/matchUtils";
import PerimeterDisplay from "./perimeter/PerimeterDisplay";
import { FIREBASE_STORAGE_BUCKET } from "./firebase";
import { viewportStyle } from "./lib/viewport";

import "./App.css";

const ScoreButtons = ({ side }: { side: "home" | "away" }) => {
  const { match, updateMatch, addGoal } = useMatch();
  const {
    renderAsset,
    controller: { roster },
  } = useController();
  const { setPerimeterOverlay, goalVideo } = usePerimeter();
  const { view } = useView();
  const { listenPrefix } = useLocalState();
  const scoreKeys = { home: "homeScore", away: "awayScore" } as const;
  const score = match[scoreKeys[side]];
  const [scorerDialogOpen, setScorerDialogOpen] = useState(false);

  const teamName = side === "home" ? match.homeTeam : match.awayTeam;
  const players = roster[side] || [];

  const handleGoal = () => {
    addGoal(side);
    if (side === "home") {
      // The goal video is operator-configured under
      // states/{location}/perimeter/goalVideo; without a configuration the
      // legacy goal-48/goal-40 pair from the active deployment's bucket is
      // used (a stale production-bucket reference would be rejected by the
      // environment-scoped overlay parser).
      const goalFiles =
        goalVideo && Object.keys(goalVideo.files).length > 0
          ? goalVideo.files
          : {
              "2": {
                name: "goal-48.mp4",
                source: `gs://${FIREBASE_STORAGE_BUCKET}/${listenPrefix}/perimeter/goal-48.mp4`,
              },
              "4": {
                name: "goal-40.mp4",
                source: `gs://${FIREBASE_STORAGE_BUCKET}/${listenPrefix}/perimeter/goal-40.mp4`,
              },
            };
      void setPerimeterOverlay({
        version: 1,
        id: crypto.randomUUID(),
        columns: [{ durationMs: 10000, files: goalFiles }],
      });
      if (view.goalGif1) {
        void renderAsset({
          key: view.goalGif1,
          type: isVideoUrl(view.goalGif1) ? assetTypes.VIDEO : assetTypes.IMAGE,
        });
        if (players.length > 0) {
          setScorerDialogOpen(true);
        }
      }
    }
  };

  return (
    <div
      className="preview-score-buttons"
      data-testid={`score-buttons-${side}`}
    >
      <Button
        size="sm"
        appearance="primary"
        color="green"
        onClick={handleGoal}
        block
      >
        +
      </Button>
      <Button
        size="sm"
        appearance="subtle"
        onClick={() => updateMatch({ [scoreKeys[side]]: score - 1 })}
        disabled={score <= 0}
        block
      >
        −
      </Button>
      <GoalScorerDialog
        open={scorerDialogOpen}
        players={players}
        teamName={teamName}
        goalGif2={resolveGoalBackground(view)}
        onClose={() => setScorerDialogOpen(false)}
      />
    </div>
  );
};

const ViewModeButtons = () => {
  const { controller, selectView } = useController();
  const { match } = useMatch();
  const { view } = controller;
  const isHandball = match.matchType === Sports.Handball;

  return (
    <div className="view-mode-buttons">
      <ButtonGroup size="xs">
        <Button
          appearance={view === VIEWS.idle ? "primary" : "default"}
          onClick={() => selectView(VIEWS.idle)}
        >
          Idle
        </Button>
        <Button
          appearance={view === VIEWS.match ? "primary" : "default"}
          onClick={() => selectView(VIEWS.match)}
        >
          Match
        </Button>
        {isHandball && (
          <Button
            appearance={view === VIEWS.control ? "primary" : "default"}
            onClick={() => selectView(VIEWS.control)}
          >
            Control
          </Button>
        )}
      </ButtonGroup>
    </div>
  );
};

const tooltipClear = <Tooltip>Birtir aftur stöðu leiksins á skjá.</Tooltip>;

const ClearOverlayButton = () => {
  const { renderAsset } = useController();
  const { clearPerimeterOverlay } = usePerimeter();

  return (
    <Whisper
      placement="bottom"
      controlId="clearoverlay-id-hover"
      trigger="hover"
      speaker={tooltipClear}
    >
      <Button
        color="cyan"
        appearance="primary"
        size="sm"
        onClick={() => {
          void renderAsset(null);
          clearPerimeterOverlay();
        }}
        block
      >
        <CloseIcon /> Hreinsa virkt overlay
      </Button>
    </Whisper>
  );
};

function App() {
  useGlobalShortcuts();
  const { controller } = useController();
  const { view: viewState } = useView();
  const { ready, status: readStatus, retry } = useFirebaseReadStatus();
  const metadataStatus = useVenueMetadataStatus();
  const {
    auth,
    listenPrefix,
    setListenPrefix,
    logout: logoutSession,
    setScreenKey,
    displayTarget,
    setDisplayTarget,
  } = useLocalState();

  const { view } = controller;
  const {
    vp,
    background,
    blackoutStart,
    blackoutEnd,
    theme,
    themePreset,
    customPresets,
  } = viewState;
  const rawAsset = controller.currentAsset || null;
  const asset = useDeferredAsset(rawAsset);

  const isBlackedOut = useNightBlackout(blackoutStart, blackoutEnd, view);
  const themeCssVars = useThemeCssVars(themePreset, theme, customPresets);
  const effectiveTheme = useMemo(
    () => resolveTheme(themePreset, theme, customPresets),
    [themePreset, theme, customPresets],
  );

  const isAuthenticated = auth.isLoaded && !auth.isEmpty;

  // Presence reporting (with per-display error diagnostics) lives in the
  // DisplayDiagnosticsProvider that wraps the whole app tree below; screens
  // report their renderer errors through that context.
  const presencePrefix = auth.isLoaded && auth.isEmpty ? listenPrefix : "";
  const displayKind =
    displayTarget?.kind === "perimeter" ? "perimeter" : "scoreboard";

  // Apply viewport fontSize to the root <html> element so all rem-based
  // content (clocks, scores, etc.) scales to the physical screen config.
  // Only stadium displays scale: they are unauthenticated and resolved a
  // screen viewport. The authenticated controller also resolves a screen
  // (for its preview), but scaling the root would resize every rsuite
  // button and control in the operator UI, so it stays at the default size.
  useEffect(() => {
    if (!isAuthenticated && vp.fontSize) {
      document.documentElement.style.fontSize = vp.fontSize;
    }
    return () => {
      document.documentElement.style.fontSize = "";
    };
  }, [isAuthenticated, vp.fontSize]);

  const renderAppTree = (): React.ReactNode => {
    // State 1: no listenPrefix, not authenticated — Controller handles screen selector + login
    if (!listenPrefix && !isAuthenticated) {
      return <Controller />;
    }

    if (!ready && readStatus.phase === "error") {
      return (
        <div className="initial-screen">
          <ReadNotice status={readStatus} retry={retry} />
          <Button
            onClick={() => {
              setDisplayTarget(null);
              setListenPrefix("");
            }}
          >
            Velja annan skjá
          </Button>
        </div>
      );
    }

    // Show spinner while waiting for auth state or Firebase data to load.
    // Black background: rsuite's bundled CSS repaints <body> white, so the
    // index.html black boot background alone does not survive past mount.
    if ((listenPrefix || isAuthenticated) && (!auth.isLoaded || !ready)) {
      return (
        <div
          style={{
            display: "flex",
            justifyContent: "center",
            alignItems: "center",
            height: "100vh",
            background: "#000",
          }}
        >
          <RingLoader color="#1675e0" size={80} />
        </div>
      );
    }

    const renderAppContents = () => {
      switch (view) {
        case VIEWS.match:
        case VIEWS.control:
          return <ScoreBoard />;
        case VIEWS.idle:
        default:
          if (isBlackedOut) return null;
          if (background !== "Blackout") {
            return <Idle />;
          }
          return null;
      }
    };

    /** Sanitize a URL for use inside CSS url() by encoding characters that could break out */
    const sanitizeCssUrl = (url: string): string =>
      url.replace(/[()'"\\]/g, (ch) => `\\${ch}`);

    const style: React.CSSProperties = {
      ...getBackground(
        isBlackedOut ? "Blackout" : background,
        effectiveTheme.backgroundImage ? undefined : listenPrefix,
      ),
      // Theme background image overrides the background selector when set
      ...(effectiveTheme.backgroundImage && !isBlackedOut
        ? {
            backgroundImage: `url(${sanitizeCssUrl(effectiveTheme.backgroundImage)})`,
            backgroundSize: "cover",
            backgroundPosition: "center",
          }
        : {}),
      ...viewportStyle(vp),
      ...themeCssVars,
    };

    // Static font-size overrides for the controller preview so that theme
    // font-size edits don't break the small preview layout (issue #178).
    // Font-family settings still apply — only sizes are pinned.
    const previewFontSizeOverrides: React.CSSProperties = {
      "--theme-score-font-size": DEFAULT_THEME.scoreBoxFontSize,
      "--theme-clock-font-size-min": DEFAULT_THEME.clockFontSizeMin,
      "--theme-clock-font-size-max": DEFAULT_THEME.clockFontSizeMax,
      "--theme-injury-font-size": DEFAULT_THEME.injuryTimeFontSize,
      "--theme-idle-text-font-size": DEFAULT_THEME.idleTextFontSize,
    } as React.CSSProperties;

    // State 2: listenPrefix set, not authenticated — display screen + disconnect button only
    if (!isAuthenticated) {
      const disconnectDisplay = () => {
        if (setDisplayTarget) {
          setDisplayTarget(null);
        } else {
          setScreenKey(null);
        }
        setListenPrefix("");
      };

      if (displayTarget?.kind === "perimeter") {
        return (
          <div>
            <PerimeterDisplay />
            <RefreshHandler />
            <Button
              color="red"
              appearance="primary"
              size="lg"
              onClick={disconnectDisplay}
              style={{ position: "fixed", bottom: 16, right: 16, zIndex: 9999 }}
            >
              Aftengja skjá
            </Button>
          </div>
        );
      }

      return (
        <div>
          <div className="App" style={style}>
            {renderAppContents()}
            {asset ? (
              <div className="overlay-container" style={viewportStyle(vp)}>
                <PlaybackAsset current={asset} />
              </div>
            ) : null}
          </div>
          <RefreshHandler />
          <Button
            color="red"
            appearance="primary"
            size="lg"
            onClick={() => {
              disconnectDisplay();
            }}
            style={{ position: "fixed", bottom: 16, right: 16, zIndex: 9999 }}
          >
            Aftengja skjá
          </Button>
        </div>
      );
    }

    // State 3: authenticated, no listenPrefix — show ONLY screen selector
    if (!listenPrefix) {
      return <Controller />;
    }

    // State 4: authenticated + listenPrefix set — full UI with disconnect/logout buttons
    const disconnectScreen = () => {
      if (setDisplayTarget) {
        setDisplayTarget(null);
      } else {
        setScreenKey(null);
      }
      setListenPrefix("");
    };

    const logout = () => {
      disconnectScreen();
      logoutSession().catch(console.error);
    };

    if (displayTarget?.kind === "perimeter") {
      return (
        <div>
          <PerimeterControl standalone />
          <ButtonGroup
            style={{ position: "fixed", bottom: 16, right: 16, zIndex: 9999 }}
          >
            <Button color="red" appearance="primary" size="lg" onClick={logout}>
              Útskrá
            </Button>
            <Button
              color="orange"
              appearance="primary"
              size="lg"
              onClick={disconnectScreen}
            >
              Aftengjast skjá
            </Button>
          </ButtonGroup>
        </div>
      );
    }

    const showController = view === VIEWS.match || view === VIEWS.idle;
    const showMatchControls = view !== VIEWS.idle;
    const scoreButtonWidth = 44;
    const sidebarWidth = 350;
    const previewWidth = sidebarWidth - scoreButtonWidth * 2;
    const vpWidth = vp.style.width || 960;
    const vpHeight = vp.style.height || 540;
    const previewScale = previewWidth / vpWidth;
    const previewHeight = Math.ceil(vpHeight * previewScale);

    return (
      <div>
        <MatchLifecycle />
        {view === VIEWS.control ? <MatchController /> : null}
        {showController && (
          <div className="controller-layout">
            <div className="controller-sidebar">
              <div className="preview-and-controls">
                <div className="preview-with-scores">
                  {showMatchControls ? (
                    <ScoreButtons side="home" />
                  ) : (
                    <div style={{ width: scoreButtonWidth, flexShrink: 0 }} />
                  )}
                  <div
                    className="scoreboard-preview"
                    style={{ height: previewHeight }}
                  >
                    <div
                      className="App"
                      style={{
                        ...style,
                        ...previewFontSizeOverrides,
                        transform: `scale(${previewScale})`,
                        transformOrigin: "top left",
                      }}
                    >
                      {renderAppContents()}
                      {asset ? (
                        <div
                          className="overlay-container"
                          style={viewportStyle(vp)}
                        >
                          <PlaybackAsset current={asset} />
                        </div>
                      ) : null}
                    </div>
                  </div>
                  {showMatchControls ? (
                    <ScoreButtons side="away" />
                  ) : (
                    <div style={{ width: scoreButtonWidth, flexShrink: 0 }} />
                  )}
                </div>
                <ViewModeButtons />
              </div>
              {controller.activeQueueId ? (
                <PlaybackBar />
              ) : (
                asset && <ClearOverlayButton />
              )}
              <SubstitutionInfo />
              {showMatchControls && <MatchActions />}
              {showMatchControls && <MatchCountdownDisplay />}
              {showMatchControls && <HomeTeamQuickActions />}
            </div>
            <div className="controller-controls">
              <Controller />
            </div>
          </div>
        )}
        {!showController && (
          <div className="App" style={style}>
            {renderAppContents()}
            {asset ? (
              <div className="overlay-container" style={viewportStyle(vp)}>
                <PlaybackAsset current={asset} />
              </div>
            ) : null}
          </div>
        )}
        <ButtonGroup
          style={{ position: "fixed", bottom: 16, right: 16, zIndex: 9999 }}
        >
          <Button color="red" appearance="primary" size="lg" onClick={logout}>
            Útskrá
          </Button>
          <Button
            color="orange"
            appearance="primary"
            size="lg"
            onClick={disconnectScreen}
          >
            Aftengjast skjá
          </Button>
        </ButtonGroup>
      </div>
    );
  };

  return (
    <DisplayDiagnosticsProvider
      listenPrefix={presencePrefix}
      displayKind={displayKind}
    >
      {ready && isAuthenticated && listenPrefix && <ResyncNotice />}
      {ready && <ReadNotice status={readStatus} retry={retry} />}
      {listenPrefix && <ReadNotice {...metadataStatus} />}
      {renderAppTree()}
    </DisplayDiagnosticsProvider>
  );
}

export default App;
