import { useEffect, useState } from "react";
import { SecureAPI, type DashboardSummary } from "../lib/secureApi";

interface RevenueSummaryProps {
  propertyId: string;
  year: number;
  month: number;
}

export function RevenueSummary({ propertyId, year, month }: RevenueSummaryProps) {
  const [data, setData] = useState<DashboardSummary | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    SecureAPI.getDashboardSummary(propertyId, year, month, controller.signal)
      .then((summary) => {
        if (!controller.signal.aborted) setData(summary);
      })
      .catch(() => {
        if (!controller.signal.aborted) setFailed(true);
      });
    return () => controller.abort();
  }, [propertyId, year, month]);

  if (failed) {
    return (
      <p role="alert" className="p-4 text-red-700 bg-red-50 rounded-lg">
        Revenue is unavailable for this property and month. Please try again later.
      </p>
    );
  }
  if (!data) return <p role="status">Loading revenue…</p>;

  // The server rounds once. Group the digits without converting money to a float.
  const displayTotal = data.total_revenue.replace(/\B(?=(\d{3})+(?!\d))/g, ",");

  return (
    <div className="bg-white rounded-xl shadow-sm border border-gray-200 p-6" aria-live="polite">
      <h2 className="text-sm font-medium text-gray-500 uppercase tracking-wide">Total Revenue</h2>
      <p className="text-3xl font-bold text-gray-900 tracking-tight mt-1 mb-6">
        {data.currency} {displayTotal}
      </p>
      <div className="grid grid-cols-2 gap-4 pt-4 border-t border-gray-100">
        <div>
          <p className="text-xs text-gray-500 font-medium uppercase tracking-wider">Property ID</p>
          <p className="text-sm font-semibold text-gray-700 font-mono mt-1">{data.property_id}</p>
        </div>
        <div>
          <p className="text-xs text-gray-500 font-medium uppercase tracking-wider">Reservations</p>
          <p className="text-sm font-semibold text-gray-700 mt-1">
            {data.reservations_count}{" "}
            <span className="font-normal text-gray-400">
              {data.reservations_count === 1 ? "booking" : "bookings"}
            </span>
          </p>
        </div>
      </div>
    </div>
  );
}
