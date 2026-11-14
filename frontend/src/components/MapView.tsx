import { useEffect, useMemo, useRef, useState } from 'react'
import L from 'leaflet'
import 'leaflet/dist/leaflet.css'
import { api, yearLabel, type Continuity, type MapCell, type MapPlace, type MapRoute } from '../api'

/* Carte schématique : chaque case de la Standard Galactic Grid = 1 unité.
   Colonne (lettre) = x, ligne (chiffre) = y vers le bas. Le fond est calculé à partir
   des données (région majoritaire de chaque case) — aucune image sous droits. */
const COLS = 26
const ROWS = 26
const ll = (x: number, y: number): L.LatLngExpression => [-y, x]

const REGION_COLORS: Record<string, string> = {
  'Deep Core': '#fff3b0',
  'Core Worlds': '#ffd166',
  Colonies: '#f4a261',
  'Inner Rim Territories': '#e76f51',
  'Inner Rim': '#e76f51',
  'Expansion Region': '#c77dff',
  'Mid Rim Territories': '#7b9cff',
  'Mid Rim': '#7b9cff',
  'Outer Rim Territories': '#4cc9f0',
  'Outer Rim': '#4cc9f0',
  'Wild Space': '#2a9d8f',
  'Unknown Regions': '#6c757d',
  'Hutt Space': '#9c6644',
  'Western Reaches': '#52b788',
}
const regionColor = (r: string | null) => (r && REGION_COLORS[r]) || '#30363d'

const PERIODS: { label: string; from: number; to: number }[] = [
  { label: 'High Republic', from: -400, to: -150 },
  { label: 'Clone Wars', from: -22, to: -19 },
  { label: 'Age of Empire', from: -19, to: 0 },
  { label: 'Galactic Civil War', from: 0, to: 5 },
  { label: 'New Republic', from: 5, to: 34 },
  { label: 'First Order', from: 34, to: 36 },
]

interface Props {
  continuity: Continuity
  selectedId: number | null
  onSelect: (id: number) => void
}

export default function MapView({ continuity, selectedId, onSelect }: Props) {
  const el = useRef<HTMLDivElement>(null)
  const map = useRef<L.Map | null>(null)
  const layers = useRef<{ cells: L.LayerGroup; routes: L.LayerGroup; places: L.LayerGroup; labels: L.LayerGroup; focus: L.LayerGroup } | null>(null)
  const [places, setPlaces] = useState<MapPlace[]>([])
  const [cells, setCells] = useState<MapCell[]>([])
  const [routes, setRoutes] = useState<MapRoute[]>([])
  const [showRoutes, setShowRoutes] = useState(true)
  const [period, setPeriod] = useState<{ from: number; to: number } | null>(null)
  const [active, setActive] = useState<Map<number, number> | null>(null)
  const onSelectRef = useRef(onSelect)
  onSelectRef.current = onSelect

  // initialisation de la carte
  useEffect(() => {
    if (!el.current) return
    const m = L.map(el.current, { crs: L.CRS.Simple, minZoom: 3, maxZoom: 9, zoomSnap: 0.25, preferCanvas: true, attributionControl: false })
    m.fitBounds([ll(0, 0), ll(COLS, ROWS)] as L.LatLngBoundsExpression)
    const g = {
      cells: L.layerGroup().addTo(m),
      routes: L.layerGroup().addTo(m),
      places: L.layerGroup().addTo(m),
      labels: L.layerGroup().addTo(m),
      focus: L.layerGroup().addTo(m),
    }
    // lignes et étiquettes de la grille
    const grid = L.layerGroup().addTo(m)
    for (let c = 0; c <= COLS; c++) L.polyline([ll(c, 0), ll(c, ROWS)], { color: '#21262d', weight: 1, interactive: false }).addTo(grid)
    for (let r = 0; r <= ROWS; r++) L.polyline([ll(0, r), ll(COLS, r)], { color: '#21262d', weight: 1, interactive: false }).addTo(grid)
    for (let c = 0; c < COLS; c++)
      L.marker(ll(c + 0.5, -0.3), { icon: L.divIcon({ className: 'grid-label', html: String.fromCharCode(65 + c) }), interactive: false }).addTo(grid)
    for (let r = 0; r < ROWS; r++)
      L.marker(ll(-0.3, r + 0.5), { icon: L.divIcon({ className: 'grid-label', html: String(r + 1) }), interactive: false }).addTo(grid)
    m.on('zoomend', () => m.getContainer().setAttribute('data-zoom', String(Math.floor(m.getZoom()))))
    m.getContainer().setAttribute('data-zoom', String(Math.floor(m.getZoom())))
    map.current = m
    layers.current = g
    return () => {
      m.remove()
    }
  }, [])

  // données
  useEffect(() => {
    Promise.all([api.mapPlaces(continuity), api.mapCells(continuity), api.mapRoutes(continuity)])
      .then(([p, c, r]) => {
        setPlaces(p)
        setCells(c)
        setRoutes(r)
      })
      .catch(() => setPlaces([]))
  }, [continuity])

  useEffect(() => {
    if (!period) {
      setActive(null)
      return
    }
    api.mapActivity(period.from, period.to, continuity).then((rows) => setActive(new Map(rows.map((r) => [r.place_id, r.n]))))
  }, [period, continuity])

  // fond : régions
  useEffect(() => {
    const g = layers.current
    if (!g) return
    g.cells.clearLayers()
    for (const c of cells) {
      L.rectangle([ll(c.col - 1, c.row - 1), ll(c.col, c.row)] as L.LatLngBoundsExpression, {
        stroke: false,
        fillColor: regionColor(c.region),
        fillOpacity: Math.min(0.08 + Math.log10(c.n_places + 1) * 0.1, 0.32),
        interactive: false,
      }).addTo(g.cells)
    }
  }, [cells])

  // routes hyperspatiales
  useEffect(() => {
    const g = layers.current
    if (!g) return
    g.routes.clearLayers()
    if (!showRoutes) return
    for (const r of routes) {
      L.polyline(r.points.map(([x, y]) => ll(x, y)), { color: '#f2c94c', weight: 1.5, opacity: 0.45 })
        .bindTooltip(r.name, { sticky: true })
        .on('click', () => onSelectRef.current(r.id))
        .addTo(g.routes)
    }
  }, [routes, showRoutes])

  // lieux
  const important = useMemo(() => [...places].sort((a, b) => b.weight - a.weight).slice(0, 60), [places])
  useEffect(() => {
    const g = layers.current
    if (!g) return
    g.places.clearLayers()
    g.labels.clearLayers()
    for (const p of places) {
      const n = active?.get(p.id)
      const dim = active && !n
      const radius = Math.max(1.5, Math.min(7, Math.log10(p.weight + 10) - 2.2) * (n ? 1.6 : 1))
      L.circleMarker(ll(p.x, p.y), {
        radius,
        weight: n ? 1.5 : 0.5,
        color: n ? '#f2c94c' : p.type === 'System' ? '#8b949e' : '#c9d1d9',
        fillColor: n ? '#f2c94c' : regionColor(p.region),
        fillOpacity: dim ? 0.15 : 0.85,
        opacity: dim ? 0.2 : 0.9,
      })
        .bindTooltip(
          `<b>${p.name}</b><br/>${p.grid}${p.grid_source !== 'self' ? ` (via ${p.grid_source})` : ''} · ${p.region ?? '?'}${
            n ? `<br/>${n} event(s) in this period` : ''
          }`,
        )
        .on('click', () => onSelectRef.current(p.id))
        .addTo(g.places)
    }
    for (const p of important) {
      L.marker(ll(p.x, p.y), { icon: L.divIcon({ className: 'place-label', html: p.name, iconSize: undefined }), interactive: false }).addTo(g.labels)
    }
  }, [places, active, important])

  // focus sur la sélection
  useEffect(() => {
    const g = layers.current
    if (!g || !map.current) return
    g.focus.clearLayers()
    const p = places.find((x) => x.id === selectedId)
    if (!p) return
    L.circleMarker(ll(p.x, p.y), { radius: 14, color: '#f2c94c', weight: 2, fill: false }).addTo(g.focus)
    map.current.flyTo(ll(p.x, p.y), Math.max(map.current.getZoom(), 6), { duration: 0.6 })
  }, [selectedId, places])

  const legend = useMemo(() => {
    const seen = new Map<string, number>()
    for (const c of cells) if (c.region) seen.set(c.region, (seen.get(c.region) ?? 0) + c.n_places)
    return [...seen.entries()].filter(([r]) => REGION_COLORS[r]).sort((a, b) => b[1] - a[1]).slice(0, 10)
  }, [cells])

  return (
    <div className="map-view">
      <div className="toolbar">
        <span className="muted">Highlight period:</span>
        {PERIODS.map((p) => (
          <button key={p.label} className={period?.from === p.from && period?.to === p.to ? 'active' : ''} onClick={() => setPeriod(p)}>
            {p.label}
          </button>
        ))}
        {period && (
          <button onClick={() => setPeriod(null)} title="Clear">
            × {yearLabel(period.from)} – {yearLabel(period.to)}
          </button>
        )}
        <span className="sep" />
        <label className="chk">
          <input type="checkbox" checked={showRoutes} onChange={(e) => setShowRoutes(e.target.checked)} /> Hyperspace routes
        </label>
        <span className="muted right">
          {places.length.toLocaleString('en')} places · {routes.length} routes
          {active ? ` · ${active.size} active in period` : ''}
        </span>
      </div>
      <div className="map-wrap">
        <div ref={el} className="map-container" />
        <div className="map-legend">
          {legend.map(([r]) => (
            <div key={r}>
              <span className="swatch" style={{ background: regionColor(r) }} /> {r}
            </div>
          ))}
        </div>
      </div>
    </div>
  )
}
