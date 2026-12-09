import type { Meta, StoryObj } from "@storybook/react-vite";
import { TextField } from "./TextField";

const meta = {
  title: "ui/TextField",
  component: TextField,
  args: { label: "Name" },
} satisfies Meta<typeof TextField>;
export default meta;
type Story = StoryObj<typeof meta>;

export const Empty: Story = {};
export const Filled: Story = { args: { defaultValue: "Área restrita" } };
export const WithError: Story = {
  args: { defaultValue: "", error: "A zone needs a name." },
};
