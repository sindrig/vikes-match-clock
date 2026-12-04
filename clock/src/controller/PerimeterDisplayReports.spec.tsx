import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { act, render, screen } from "@testing-library/react";
import PerimeterDisplayReports from "./PerimeterDisplayReports";
import { usePerimeter } from "../contexts/FirebaseStateContext";
import { useLocalState } from "../contexts/LocalStateContext";
import useScreenReports from "../hooks/useScreenReports";
import useConnectedScreens from "../hooks/useConnectedScreens";
import {
  SCREEN_HEARTBEAT_STALE_MS,
  type ScreenReportEntry,
} from "../lib/screenPresence";

vi.mock("../contexts/FirebaseStateContext", () => ({
  usePerimeter: vi.fn(),
}));

vi.mock("../contexts/LocalStateContext", () => ({
  useLocalState: vi.fn(),
}));

vi.mock("../hooks/useScreenReports", () => ({
  default: vi.fn(),
}));

const mockedUsePerimeter = vi.mocked(usePerimeter);
const mockedUseLocalState = vi.mocked(useLocalState);
const mockedUseScreenReports = vi.mocked(useScreenReports);

const fixedNow = 1_700_000_000_000;

const entry = (
  overrides: Partial<ScreenReportEntry> & { connectionId: string },
): ScreenReportEntry => ({
  displayKind: "perimeter",
  label: "",
  resolution: "",
  error: "",
  errorAt: 0,
  connectedAt: fixedNow,
  lastHeartbeat: fixedNow,
  ...overrides,
});

describe("PerimeterDisplayReports", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockedUsePerimeter.mockReturnValue({
      getServerTime: () => fixedNow,
    } as unknown as ReturnType<typeof usePerimeter>);
    mockedUseLocalState.mockReturnValue({
      listenPrefix: "vikuti",
    } as unknown as ReturnType<typeof useLocalState>);
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("warns when no perimeter screen is connected", () => {
    mockedUseScreenReports.mockReturnValue([]);
    render(<PerimeterDisplayReports />);

    expect(screen.getByText(/Enginn jaðarskjár svarar/)).toBeInTheDocument();
    expect(screen.getByText("0 tengdir")).toBeInTheDocument();
  });

  it("lists connected screens with a healthy badge", () => {
    mockedUseScreenReports.mockReturnValue([
      entry({
        connectionId: "conn-1",
        label: "Skjár AAAA",
        resolution: "3840x1080",
      }),
    ]);
    render(<PerimeterDisplayReports />);

    expect(screen.getByText("Skjár AAAA")).toBeInTheDocument();
    expect(screen.getByText("3840x1080")).toBeInTheDocument();
    expect(screen.getByText("1 tengdur")).toBeInTheDocument();
    expect(screen.getByText("Í lagi")).toBeInTheDocument();
    expect(screen.queryByText(/Ósvöruð/)).not.toBeInTheDocument();
  });

  it("shows the last reported error and its time", () => {
    mockedUseScreenReports.mockReturnValue([
      entry({
        connectionId: "conn-1",
        label: "Skjár AAAA",
        error: "Storage generation unavailable",
        errorAt: fixedNow - 24 * 60 * 60_000,
      }),
    ]);
    render(<PerimeterDisplayReports />);

    expect(
      screen.getByText(/Storage generation unavailable/),
    ).toBeInTheDocument();
    expect(screen.getByText("Villa")).toBeInTheDocument();
    expect(screen.getByText("1 tengdur")).toBeInTheDocument();
    // The healthy badge is not rendered for an errored screen.
    expect(screen.queryByText("Í lagi")).not.toBeInTheDocument();
  });

  it("filters non-perimeter screens out of the list", () => {
    mockedUseScreenReports.mockReturnValue([
      entry({
        connectionId: "conn-board",
        displayKind: "scoreboard",
        label: "Skjáborð",
      }),
      entry({ connectionId: "conn-perim", label: "Skjár AAAA" }),
    ]);
    render(<PerimeterDisplayReports />);

    expect(screen.getByText("Skjár AAAA")).toBeInTheDocument();
    expect(screen.queryByText("Skjáborð")).not.toBeInTheDocument();
    expect(screen.getByText("1 tengdur")).toBeInTheDocument();
  });

  it("flags a screen whose heartbeat is stale", () => {
    mockedUseScreenReports.mockReturnValue([
      entry({
        connectionId: "conn-1",
        label: "Skjár AAAA",
        lastHeartbeat: fixedNow - 5 * 60 * 1000,
      }),
    ]);
    render(<PerimeterDisplayReports />);

    expect(screen.getByText("0 tengdir")).toBeVisible();
    expect(screen.getByText(/Enginn jaðarskjár svarar/)).toBeVisible();
    expect(screen.getByText("Ósvöruð (1)")).toBeVisible();
    expect(screen.getByText("Ósvöruð")).not.toBeVisible();
    expect(screen.getAllByText(/Síðasta merki:/)[0]).toBeVisible();
  });

  it("hides stale errors from the current alerts and counts only responding sessions", () => {
    mockedUseScreenReports.mockReturnValue([
      ...Array.from({ length: 12 }, (_, n) =>
        entry({
          connectionId: `old-${n}`,
          label: "Skjár 62A7",
          error: n === 0 ? "Storage generation unavailable" : "",
          lastHeartbeat: fixedNow - SCREEN_HEARTBEAT_STALE_MS - 1 - n,
        }),
      ),
      entry({ connectionId: "current", label: "Skjár 62A7" }),
      entry({ connectionId: "board", displayKind: "scoreboard" }),
    ]);
    function VenueCount() {
      return <span>Venue count: {useConnectedScreens("vikuti")}</span>;
    }
    render(
      <>
        <VenueCount />
        <PerimeterDisplayReports />
      </>,
    );

    expect(screen.getByText("Venue count: 2")).toBeVisible();
    expect(screen.getByText("1 tengdur")).toBeVisible();
    expect(screen.getByText("Ósvöruð (12)")).toBeVisible();
    expect(screen.queryByText("Villa")).not.toBeInTheDocument();
    expect(
      screen.getByText(/Síðast tilkynnt villa: Storage generation unavailable/),
    ).not.toBeVisible();
  });

  it("ages out both counts without a new snapshot and allows the same label on independent sessions", async () => {
    vi.useFakeTimers({ now: fixedNow });
    mockedUsePerimeter.mockReturnValue({
      getServerTime: Date.now,
    } as unknown as ReturnType<typeof usePerimeter>);
    const at = fixedNow - SCREEN_HEARTBEAT_STALE_MS;
    mockedUseScreenReports.mockReturnValue([
      entry({
        connectionId: "one",
        label: "Shared",
        connectedAt: at,
        lastHeartbeat: 0,
      }),
      entry({ connectionId: "two", label: "Shared", lastHeartbeat: at }),
    ]);
    function VenueCount() {
      return <span>Venue count: {useConnectedScreens("vikuti")}</span>;
    }
    render(
      <>
        <VenueCount />
        <PerimeterDisplayReports />
      </>,
    );

    expect(screen.getByText("Venue count: 2")).toBeVisible();
    expect(screen.getByText("2 tengdir")).toBeVisible();
    await act(async () => {
      await vi.advanceTimersByTimeAsync(30_000);
    });
    expect(screen.getByText("Venue count: 0")).toBeVisible();
    expect(screen.getByText("0 tengdir")).toBeVisible();
    expect(screen.getByText("Ósvöruð (2)")).toBeVisible();
  });

  it("ignores stale flags while the server time is unavailable", () => {
    mockedUsePerimeter.mockReturnValue({
      getServerTime: () => 0,
    } as unknown as ReturnType<typeof usePerimeter>);
    mockedUseScreenReports.mockReturnValue([
      entry({
        connectionId: "conn-1",
        label: "Skjár AAAA",
        lastHeartbeat: 0,
        connectedAt: 1,
      }),
    ]);
    render(<PerimeterDisplayReports />);

    expect(screen.getByText("Í lagi")).toBeInTheDocument();
  });
});
