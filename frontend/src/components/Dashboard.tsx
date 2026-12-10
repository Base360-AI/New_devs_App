import React, { useEffect, useState } from "react";
import { RevenueSummary } from "./RevenueSummary";
import { SecureAPI } from "../lib/secureApi";

interface Property {
  id: string;
  name: string;
}

const Dashboard: React.FC = () => {
  const [properties, setProperties] = useState<Property[]>([]);
  const [selectedProperty, setSelectedProperty] = useState('');
  const [selectedDate, setSelectedDate] = useState(() => {
    const now = new Date();
    return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}`;
  });
  const [selectedYear, selectedMonth] = selectedDate.split('-').map(Number);
  const [loadingProperties, setLoadingProperties] = useState(true);
  const [propertiesError, setPropertiesError] = useState('');

  useEffect(() => {
    let cancelled = false;

    const fetchProperties = async () => {
      setLoadingProperties(true);
      setPropertiesError('');
      try {
        const response = await SecureAPI.getProperties();
        if (cancelled) return;
        const list = response?.properties ?? [];
        setProperties(list);
        setSelectedProperty(list[0]?.id ?? '');
      } catch (err) {
        if (cancelled) return;
        console.error(err);
        setPropertiesError('Failed to load properties');
      } finally {
        if (!cancelled) setLoadingProperties(false);
      }
    };

    fetchProperties();
    return () => {
      cancelled = true;
    };
  }, []);

  return (
    <div className="p-4 lg:p-6 min-h-full">
      <div className="max-w-7xl mx-auto">
        <h1 className="text-2xl font-bold mb-6 text-gray-900">Property Management Dashboard</h1>

        <div className="bg-white rounded-lg shadow-sm border border-gray-200 p-4 lg:p-6">
          <div className="mb-6">
            <div className="flex flex-col sm:flex-row sm:justify-between sm:items-start gap-4">
              <div>
                <h2 className="text-lg lg:text-xl font-medium text-gray-900 mb-2">Revenue Overview</h2>
                <p className="text-sm lg:text-base text-gray-600">
                  Monthly performance insights for your properties
                </p>
              </div>

              <div className="flex flex-col sm:flex-row gap-4">
              {/* Date Selector (revenue is shown for the month of the chosen date) */}
              <div className="flex flex-col sm:items-end">
                <label className="text-xs font-medium text-gray-700 mb-1">Select Date</label>
                <input
                  type="date"
                  min="1970-01-01"
                  value={selectedDate}
                  onChange={(e) => {
                    // Ignore incomplete values (e.g. a year still being typed)
                    const value = e.target.value;
                    if (value && Number(value.split('-')[0]) >= 1970) setSelectedDate(value);
                  }}
                  className="block w-full sm:w-auto px-3 py-2 border border-gray-300 rounded-md shadow-sm focus:outline-none focus:ring-blue-500 focus:border-blue-500 text-sm"
                />
              </div>

              {/* Property Selector */}
              <div className="flex flex-col sm:items-end">
                <label className="text-xs font-medium text-gray-700 mb-1">Select Property</label>
                <select
                  value={selectedProperty}
                  onChange={(e) => setSelectedProperty(e.target.value)}
                  disabled={loadingProperties || properties.length === 0}
                  className="block w-full sm:w-auto min-w-[200px] px-3 py-2 border border-gray-300 rounded-md shadow-sm focus:outline-none focus:ring-blue-500 focus:border-blue-500 text-sm"
                >
                  {loadingProperties && <option value="">Loading properties...</option>}
                  {!loadingProperties && properties.length === 0 && (
                    <option value="">{propertiesError || 'No properties found'}</option>
                  )}
                  {properties.map((property) => (
                    <option key={property.id} value={property.id}>
                      {property.name}
                    </option>
                  ))}
                </select>
              </div>
              </div>
            </div>
          </div>

          <div className="space-y-6">
            {selectedProperty && (
              <RevenueSummary
                propertyId={selectedProperty}
                month={selectedMonth}
                year={selectedYear}
              />
            )}
          </div>
        </div>
      </div>
    </div>
  );
};

export default Dashboard;
