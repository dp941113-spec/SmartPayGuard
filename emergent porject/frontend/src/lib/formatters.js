export const money = (n) =>
  new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    maximumFractionDigits: 0,
  }).format(n || 0);

export const riskClass = (r) => `risk-${(r || "low").toLowerCase()}`;

export const formatDateTime = (value) => {
  if (!value) return "Unavailable";
  const dateOnly = /^\d{4}-\d{2}-\d{2}$/.test(value);
  const date = dateOnly
    ? new Date(`${value}T00:00:00`)
    : new Date(value);
  if (Number.isNaN(date.getTime())) return "Unavailable";
  return dateOnly ? date.toLocaleDateString() : date.toLocaleString();
};
