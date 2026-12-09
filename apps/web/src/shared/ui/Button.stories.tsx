import type { Meta, StoryObj } from "@storybook/react-vite";
import { Button } from "./Button";

const meta = {
  title: "ui/Button",
  component: Button,
  args: { children: "Acknowledge" },
} satisfies Meta<typeof Button>;
export default meta;
type Story = StoryObj<typeof meta>;

export const Primary: Story = { args: { variant: "primary" } };
export const Secondary: Story = { args: { variant: "secondary", children: "Locate" } };
export const Danger: Story = { args: { variant: "danger", children: "Delete zone" } };
export const Busy: Story = {
  args: { variant: "primary", busy: true, busyLabel: "Acknowledging…" },
};
export const Disabled: Story = { args: { variant: "primary", disabled: true } };
