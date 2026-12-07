import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import { SUS_QUESTIONS, SusSurvey } from "../src/SusSurvey";

afterEach(cleanup);

it("requires all answers and consent before submit", async () => {
  const submit = vi.fn(async () => undefined);
  render(<SusSurvey onSubmit={submit} />);
  const button = screen.getByRole("button", { name: "Submit" });
  expect((button as HTMLButtonElement).disabled).toBe(true);
  expect(screen.getAllByRole("radio")).toHaveLength(SUS_QUESTIONS.length * 5);

  for (let index = 0; index < SUS_QUESTIONS.length; index += 1) {
    fireEvent.click(screen.getAllByRole("radio")[index * 5]!);
  }
  expect((button as HTMLButtonElement).disabled).toBe(true);
  fireEvent.click(screen.getByRole("checkbox"));
  expect((button as HTMLButtonElement).disabled).toBe(false);
  fireEvent.click(button);
  expect(submit).toHaveBeenCalledWith(Array(10).fill(1), true);
  expect(await screen.findByRole("status").then((node) => node.textContent)).toBe("Response recorded");
});
