import { render, screen } from "@testing-library/react";
import { BrowserRouter } from "react-router-dom";
import Landing from "./Landing";

describe("Landing page", () => {
  const renderLanding = () =>
    render(
      <BrowserRouter>
        <Landing />
      </BrowserRouter>
    );

  it("renders the headline", () => {
    renderLanding();
    expect(
      screen.getByRole("heading", { name: /know what to reorder, and why/i })
    ).toBeInTheDocument();
  });

  it("renders the CTA link to /", () => {
    renderLanding();
    const cta = screen.getByRole("link", { name: /open the workspace/i });
    expect(cta).toBeInTheDocument();
    expect(cta).toHaveAttribute("href", "/");
  });

  it("renders the synthetic data label", () => {
    renderLanding();
    expect(
      screen.getByText(/first-party demonstration with synthetic data/i)
    ).toBeInTheDocument();
  });

  it("does not contain any percent signs", () => {
    renderLanding();
    expect(screen.queryAllByText(/%/u)).toHaveLength(0);
  });

  it("does not contain any currency figures", () => {
    renderLanding();
    expect(screen.queryAllByText(/[$€£¥₹]/u)).toHaveLength(0);
  });
});
