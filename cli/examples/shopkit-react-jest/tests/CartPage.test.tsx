import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, jest, test } from "@jest/globals";
import { CartPage } from "../src/shop-ui";

const ITEMS = [
  { sku: "A1", name: "Mug", price: 12, qty: 2 },
  { sku: "B2", name: "Tea", price: 16, qty: 1 },
];

afterEach(cleanup);

describe("Cart", () => {
  test("shows the items and the total", () => {
    render(<CartPage initialItems={ITEMS} store={{ save: jest.fn() }} />);
    expect(screen.getByText("Mug")).toBeTruthy();
    expect(screen.getByText("Total $40.00")).toBeTruthy();
  });

  test("applies a discount code", async () => {
    const user = userEvent.setup();
    render(<CartPage initialItems={ITEMS} store={{ save: jest.fn() }} />);
    await user.type(screen.getByLabelText("Discount code"), "SAVE10");
    await user.click(screen.getByText("Apply"));
    expect(screen.getByText("Total $36.00")).toBeTruthy();
  });

  test("says when a code isn't one", async () => {
    const user = userEvent.setup();
    render(<CartPage initialItems={ITEMS} store={{ save: jest.fn() }} />);
    await user.type(screen.getByLabelText("Discount code"), "FREE");
    await user.click(screen.getByText("Apply"));
    expect(screen.getByRole("alert").textContent).toBe("FREE isn't a discount code");
  });

  test("removing an item saves the smaller cart", async () => {
    const user = userEvent.setup();
    const store = { save: jest.fn() };
    render(<CartPage initialItems={ITEMS} store={store} />);
    await user.click(screen.getByText("Remove Mug"));
    expect(screen.getByText("Total $16.00")).toBeTruthy();
    expect(store.save).toHaveBeenLastCalledWith([ITEMS[1]], null);
  });

  test("an empty cart says so", () => {
    render(<CartPage initialItems={[]} store={{ save: jest.fn() }} />);
    expect(screen.getByText("Your cart is empty")).toBeTruthy();
  });
});
