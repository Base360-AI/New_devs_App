import { useEffect, useState } from "react";
import { useAuth } from "../contexts/AuthContext.new";
import { SecureAPI, type DashboardProperty } from "../lib/secureApi";
import { RevenueSummary } from "./RevenueSummary";

const controlStyle = "block mt-1 w-full px-3 py-2 border border-gray-300 rounded-md shadow-sm focus:ring-blue-500 focus:border-blue-500 text-sm text-gray-900 font-normal";

const months = [
  "January", "February", "March", "April", "May", "June",
  "July", "August", "September", "October", "November", "December",
];

function RevenueOverview() {
  const [properties, setProperties] = useState<DashboardProperty[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [selectedId, setSelectedId] = useState("");
  // The assignment's sample reservations are for March 2024.
  const [month, setMonth] = useState(3);
  const [yearText, setYearText] = useState("2024");
  const year = Number(yearText);
  const property = properties?.find((item) => item.id === selectedId);

  useEffect(() => {
    const controller = new AbortController();
    SecureAPI.getDashboardProperties(controller.signal)
      .then((items) => {
        if (controller.signal.aborted) return;
        setProperties(items);
        setSelectedId(items[0]?.id ?? "");
      })
      .catch(() => {
        if (!controller.signal.aborted) setFailed(true);
      });
    return () => controller.abort();
  }, []);

  if (failed) return <p role="alert">Properties are unavailable. Please refresh to try again.</p>;
  if (!properties) return <p role="status">Loading properties…</p>;
  if (!property) return <p>No properties are assigned to this account.</p>;

  return (
    <div className="bg-white rounded-lg shadow-sm border border-gray-200 p-4 lg:p-6">
      <div className="mb-6 flex flex-wrap justify-between items-center gap-4">
        <div>
          <h2 className="text-lg lg:text-xl font-medium text-gray-900 mb-2">Revenue Overview</h2>
          <p className="text-sm text-gray-600">Based on check-in dates in {property.timezone}</p>
        </div>
        <div className="flex flex-wrap gap-4">
          <label className="text-xs font-medium text-gray-700">
            Select Property
            <select
              value={selectedId}
              onChange={(event) => setSelectedId(event.target.value)}
              className={controlStyle}
            >
              {properties.map((item) => (
                <option key={item.id} value={item.id}>{item.name}</option>
              ))}
            </select>
          </label>
          <label className="text-xs font-medium text-gray-700">
            Reporting month
            <select value={month} onChange={(e) => setMonth(Number(e.target.value))} className={controlStyle}>
              {months.map((name, index) => <option key={name} value={index + 1}>{name}</option>)}
            </select>
          </label>
          <label className="text-xs font-medium text-gray-700">
            Year
            <input type="number" min="2" max="9998" required value={yearText}
              onChange={(e) => setYearText(e.target.value)} className={controlStyle} />
          </label>
        </div>
      </div>
      {Number.isInteger(year) && year >= 2 && year <= 9998 ? (
        <RevenueSummary
          key={`${property.id}:${year}:${month}`}
          propertyId={property.id}
          year={year}
          month={month}
        />
      ) : (
        <p role="status">Choose a valid reporting month to see revenue.</p>
      )}
    </div>
  );
}

export default function Dashboard() {
  const { user } = useAuth();
  return (
    <div className="p-4 lg:p-6 min-h-full">
      <div className="max-w-7xl mx-auto">
        <h1 className="text-2xl font-bold mb-6 text-gray-900">Property Management Dashboard</h1>
        {user && <RevenueOverview key={`${user.id}:${user.tenant_id}`} />}
      </div>
    </div>
  );
}
