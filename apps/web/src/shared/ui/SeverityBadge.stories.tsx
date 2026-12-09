import type { Meta, StoryObj } from "@storybook/react-vite";
import { SeverityBadge } from "./SeverityBadge";

const meta = { title: "ui/SeverityBadge", component: SeverityBadge } satisfies Meta<
  typeof SeverityBadge
>;
export default meta;
type Story = StoryObj<typeof meta>;

export const High: Story = { args: { severity: "high" } };
export const Medium: Story = { args: { severity: "medium" } };
export const Info: Story = { args: { severity: "info" } };
export const UnknownFallsBackToInfo: Story = { args: { severity: "catastrophic" } };
