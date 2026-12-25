import { useCallback, useEffect, useState } from 'react';
import { getApartments, type Apartment } from '../api/apartments';
import { getEmployees } from '../api/employees';
import { getSites } from '../api/sites';
import { errorMessage } from '../components/apartments/shared';
import type { Employee, Site } from '../types';

/** The apartments, and the sites and active employees to choose from. */
export function useApartmentData(enabled: boolean) {
  const [apartments, setApartments] = useState<Apartment[] | null>(null);
  const [sites, setSites] = useState<Site[]>([]);
  const [employees, setEmployees] = useState<Employee[]>([]);
  const [error, setError] = useState<string | null>(null);

  const reload = useCallback(async () => {
    try {
      setApartments(await getApartments());
    } catch (caught) {
      setError(errorMessage(caught, 'שגיאה בטעינת הדירות'));
    }
  }, []);

  useEffect(() => {
    if (!enabled) return;
    void reload();
    Promise.all([getSites({ active: false }), getEmployees({ active: true })])
      .then(([siteRows, employeeRows]) => {
        setSites(siteRows);
        setEmployees(employeeRows);
      })
      .catch((caught) => setError(errorMessage(caught, 'שגיאה בטעינת הנתונים')));
  }, [enabled, reload]);

  return { apartments, sites, employees, error, reload };
}
