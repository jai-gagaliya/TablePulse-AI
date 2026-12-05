import React, { useEffect, useState } from 'react';
import { Plus, Save, Trash2, UserPlus } from 'lucide-react';
import { api } from '../api/client';
import { useApp } from '../context/AppContext';
import type { User, UserRole } from '../types';

export function SettingsPage() {
  const { settings, tables, cameras, refreshAll, refreshSettings } = useApp();
  const [name, setName] = useState(settings?.name || '');
  const [occupySec, setOccupySec] = useState(settings?.occupy_confirm_seconds ?? 5);
  const [vacateSec, setVacateSec] = useState(settings?.vacate_confirm_seconds ?? 12);
  const [graceSec, setGraceSec] = useState(settings?.grace_period_seconds ?? 6);
  const [autoClean, setAutoClean] = useState(settings?.auto_needs_cleaning ?? true);
  const [yoloModel, setYoloModel] = useState(settings?.yolo_model || 'yolov8s.pt');
  const [statusMsg, setStatusMsg] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  // Add table state
  const [tblNum, setTblNum] = useState('');
  const [tblCap, setTblCap] = useState(4);
  const [tblZone, setTblZone] = useState(settings?.zones?.[0] || 'Main Dining');
  const [tblCamId, setTblCamId] = useState('');

  // Staff list & creation
  const [staff, setStaff] = useState<User[]>([]);
  const [staffName, setStaffName] = useState('');
  const [staffEmail, setStaffEmail] = useState('');
  const [staffPass, setStaffPass] = useState('');
  const [staffRole, setStaffRole] = useState<UserRole>('receptionist');

  useEffect(() => {
    if (!settings) return;
    setName(settings.name);
    setOccupySec(settings.occupy_confirm_seconds);
    setVacateSec(settings.vacate_confirm_seconds);
    setGraceSec(settings.grace_period_seconds);
    setAutoClean(settings.auto_needs_cleaning);
    setYoloModel(settings.yolo_model || 'yolov8s.pt');
    if (settings.zones?.length) setTblZone((prev) => prev || settings.zones[0]);
  }, [settings]);

  useEffect(() => {
    api.listUsers().then(setStaff).catch(() => {});
  }, []);

  const handleSaveSettings = async (e: React.FormEvent) => {
    e.preventDefault();
    setErrorMsg(null);
    setStatusMsg(null);
    try {
      await api.updateSettings({
        name: name.trim(),
        occupy_confirm_seconds: occupySec,
        vacate_confirm_seconds: vacateSec,
        grace_period_seconds: graceSec,
        auto_needs_cleaning: autoClean,
        yolo_model: yoloModel,
      });
      await refreshSettings();
      setStatusMsg('Settings saved. Timing updates apply immediately; YOLO model changes apply on next camera CV start/restart.');
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : 'Unable to save settings');
    }
  };

  const handleAddTable = async (e: React.FormEvent) => {
    e.preventDefault();
    setErrorMsg(null);
    setStatusMsg(null);
    try {
      const count = tables.length;
      await api.createTable({
        table_number: tblNum.trim(),
        capacity: tblCap,
        zone: tblZone,
        floor_x: 8 + (count % 4) * 21,
        floor_y: 12 + (Math.floor(count / 4) % 4) * 20,
        camera_id: tblCamId || null,
      });
      setTblNum('');
      await refreshAll();
      setStatusMsg('Table added to floor plan.');
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : 'Unable to add table');
    }
  };

  const handleAddStaff = async (e: React.FormEvent) => {
    e.preventDefault();
    setErrorMsg(null);
    setStatusMsg(null);
    try {
      await api.createUser({
        name: staffName.trim(),
        email: staffEmail.trim(),
        password: staffPass,
        role: staffRole,
      });
      setStaffName('');
      setStaffEmail('');
      setStaffPass('');
      setStaff(await api.listUsers());
      setStatusMsg('Staff account created.');
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : 'Unable to create staff account');
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-semibold tracking-tight text-slate-900">Restaurant & AI Settings</h1>
        <p className="text-xs text-slate-500">
          Configure table inventory, temporal CV confirmation delays, and staff access roles.
        </p>
      </div>

      {errorMsg && (
        <div role="alert" className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-2.5 text-xs text-rose-700">
          {errorMsg}
        </div>
      )}

      {statusMsg && (
        <div role="status" className="rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-xs text-emerald-800">
          {statusMsg}
        </div>
      )}

      {/* Restaurant & CV Timing Settings */}
      <form onSubmit={handleSaveSettings} className="rounded-xl border border-slate-200 bg-white p-4 sm:p-5 shadow-xs space-y-4">
        <h2 className="text-sm font-semibold text-slate-900">Computer Vision & Workspace Configuration</h2>
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-5">
          <div>
            <label htmlFor="set-rest-name" className="block text-xs font-medium text-slate-700">Restaurant Name</label>
            <input
              id="set-rest-name"
              type="text"
              required
              value={name}
              onChange={(e) => setName(e.target.value)}
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
            />
          </div>
          <div>
            <label htmlFor="set-occ-sec" className="block text-xs font-medium text-slate-700">
              Occupy Confirmation (sec)
            </label>
            <input
              id="set-occ-sec"
              type="number"
              min={1}
              max={60}
              step={0.5}
              value={occupySec}
              onChange={(e) => setOccupySec(Number(e.target.value))}
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
            />
            <span className="text-[10px] text-slate-400">Prevents passing waiters triggering occupied</span>
          </div>
          <div>
            <label htmlFor="set-vac-sec" className="block text-xs font-medium text-slate-700">
              Vacate Confirmation (sec)
            </label>
            <input
              id="set-vac-sec"
              type="number"
              min={2}
              max={120}
              step={1}
              value={vacateSec}
              onChange={(e) => setVacateSec(Number(e.target.value))}
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
            />
            <span className="text-[10px] text-slate-400">Grace period for brief seat departures</span>
          </div>
          <div>
            <label htmlFor="set-grace-sec" className="block text-xs font-medium text-slate-700">
              Occlusion Grace (sec)
            </label>
            <input
              id="set-grace-sec"
              type="number"
              min={0}
              max={60}
              step={0.5}
              value={graceSec}
              onChange={(e) => setGraceSec(Number(e.target.value))}
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
            />
          </div>
          <div>
            <label htmlFor="set-yolo-model" className="block text-xs font-medium text-slate-700">
              YOLO Detection Model
            </label>
            <select
              id="set-yolo-model"
              value={yoloModel}
              onChange={(e) => setYoloModel(e.target.value)}
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
            >
              <option value="yolov8s.pt">yolov8s.pt (Recommended — Balanced)</option>
              <option value="yolov8n.pt">yolov8n.pt (Fast — Low CPU)</option>
              <option value="yolov8m.pt">yolov8m.pt (High Accuracy — GPU/Heavy CPU)</option>
            </select>
            <span className="text-[10px] text-slate-400">Applies when starting/restarting cameras</span>
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-3 pt-2">
          <label className="inline-flex items-center gap-2 text-xs font-medium text-slate-700">
            <input
              type="checkbox"
              checked={autoClean}
              onChange={(e) => setAutoClean(e.target.checked)}
              className="h-4 w-4 rounded border-slate-300 accent-slate-900"
            />
            Automatically mark vacated tables as "Needs Cleaning" (Yellow)
          </label>
          <button
            type="submit"
            className="inline-flex items-center gap-1.5 rounded-lg bg-slate-900 px-4 py-2 text-xs font-semibold text-white hover:bg-slate-800"
          >
            <Save className="h-3.5 w-3.5" />
            Save Settings
          </button>
        </div>
      </form>

      {/* Table Configuration */}
      <div className="rounded-xl border border-slate-200 bg-white p-4 sm:p-5 shadow-xs space-y-4">
        <h2 className="text-sm font-semibold text-slate-900">Manage Tables ({tables.length})</h2>
        <form onSubmit={handleAddTable} className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-5">
          <input
            type="text"
            required
            placeholder="Table # (e.g. T14)"
            value={tblNum}
            onChange={(e) => setTblNum(e.target.value)}
            className="rounded-lg border border-slate-300 px-3 py-2 text-sm"
          />
          <input
            type="number"
            min={1}
            max={24}
            required
            value={tblCap}
            onChange={(e) => setTblCap(Number(e.target.value))}
            className="rounded-lg border border-slate-300 px-3 py-2 text-sm"
          />
          <select
            value={tblZone}
            onChange={(e) => setTblZone(e.target.value)}
            className="rounded-lg border border-slate-300 px-3 py-2 text-sm"
          >
            {(settings?.zones || ['Main Dining', 'Window Booths', 'Patio', 'Bar Lounge']).map((z) => (
              <option key={z} value={z}>{z}</option>
            ))}
          </select>
          <select
            value={tblCamId}
            onChange={(e) => setTblCamId(e.target.value)}
            className="rounded-lg border border-slate-300 px-3 py-2 text-sm"
          >
            <option value="">No camera linked</option>
            {cameras.map((c) => (
              <option key={c.id} value={c.id}>{c.name}</option>
            ))}
          </select>
          <button
            type="submit"
            className="inline-flex items-center justify-center gap-1.5 rounded-lg bg-slate-900 px-3 py-2 text-xs font-semibold text-white hover:bg-slate-800"
          >
            <Plus className="h-4 w-4" />
            Add Table
          </button>
        </form>

        <div className="grid grid-cols-1 min-[360px]:grid-cols-2 gap-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-6">
          {tables.map((t) => (
            <div key={t.id} className="flex items-center justify-between rounded-lg border border-slate-200 px-3 py-2 text-xs">
              <div>
                <div className="font-semibold text-slate-900">{t.table_number}</div>
                <div className="text-[10px] text-slate-500">{t.capacity}p • {t.zone}</div>
              </div>
              <button
                type="button"
                aria-label={`Delete ${t.table_number}`}
                onClick={async () => {
                  setErrorMsg(null);
                  try {
                    await api.deleteTable(t.id);
                    await refreshAll();
                  } catch (err: unknown) {
                    setErrorMsg(err instanceof Error ? err.message : 'Unable to delete table');
                  }
                }}
                className="text-slate-400 hover:text-rose-600"
              >
                <Trash2 className="h-3.5 w-3.5" />
              </button>
            </div>
          ))}
        </div>
      </div>

      {/* Staff Management */}
      <div className="rounded-xl border border-slate-200 bg-white p-4 sm:p-5 shadow-xs space-y-4">
        <h2 className="text-sm font-semibold text-slate-900">Staff Accounts</h2>
        <form onSubmit={handleAddStaff} className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-5">
          <input
            type="text"
            required
            placeholder="Full Name"
            value={staffName}
            onChange={(e) => setStaffName(e.target.value)}
            className="rounded-lg border border-slate-300 px-3 py-2 text-sm"
          />
          <input
            type="email"
            required
            placeholder="staff@restaurant.com"
            value={staffEmail}
            onChange={(e) => setStaffEmail(e.target.value)}
            className="rounded-lg border border-slate-300 px-3 py-2 text-sm"
          />
          <input
            type="password"
            required
            minLength={6}
            placeholder="Password (min 6)"
            value={staffPass}
            onChange={(e) => setStaffPass(e.target.value)}
            className="rounded-lg border border-slate-300 px-3 py-2 text-sm"
          />
          <select
            value={staffRole}
            onChange={(e) => setStaffRole(e.target.value as UserRole)}
            className="rounded-lg border border-slate-300 px-3 py-2 text-sm"
          >
            <option value="receptionist">Receptionist</option>
            <option value="admin">Administrator</option>
          </select>
          <button
            type="submit"
            className="inline-flex items-center justify-center gap-1.5 rounded-lg bg-slate-900 px-3 py-2 text-xs font-semibold text-white hover:bg-slate-800"
          >
            <UserPlus className="h-4 w-4" />
            Add Staff
          </button>
        </form>

        <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-3">
          {staff.map((u) => (
            <div key={u.id} className="flex min-w-0 items-center justify-between gap-2 rounded-lg border border-slate-200 px-3.5 py-2.5 text-xs">
              <div className="min-w-0">
                <div className="truncate font-semibold text-slate-900">{u.name}</div>
                <div className="truncate text-slate-500">{u.email}</div>
              </div>
              <span className="shrink-0 rounded-full bg-slate-100 px-2 py-0.5 text-[10px] font-semibold uppercase text-slate-700">
                {u.role}
              </span>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
