// Small display helpers shared by the customer and staff screens.

export const money = (amount: string | number) => `$${Number(amount).toFixed(2)}`;

export const when = (iso: string) => new Date(iso).toLocaleString();

export const refundStatusLabel: Record<string, string> = {
  pending_review: "Waiting for review",
  approved: "Approved",
  rejected: "Rejected",
};

export const ticketTopicLabel: Record<string, string> = {
  refund_exception: "Refund exception",
  damaged_item: "Damaged item",
  delivery_problem: "Delivery problem",
  other: "Other",
};

// Order log actions in words, for the staff review screen.
export const eventLabel: Record<string, string> = {
  cancelled: "Cancelled",
  refund_requested: "Refund requested, waiting for review",
  refund_approved: "Refund approved",
  refund_rejected: "Refund rejected",
};
