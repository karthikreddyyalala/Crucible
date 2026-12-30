import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { expect, it } from "vitest";
import { Privacy } from "./Privacy";

it("says what happens to a trial without an account", () => {
  render(<MemoryRouter><Privacy /></MemoryRouter>);
  const section = screen.getByRole("heading", { name: "Trying it without an account" }).closest("section");
  for (const fact of [/Claude on Amazon Bedrock/, /24 hours/, /no name, email or address/, /scrambled/, /speech service/]) {
    expect(section).toHaveTextContent(fact);
  }
});
