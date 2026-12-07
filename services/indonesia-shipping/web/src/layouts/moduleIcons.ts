import type { Component } from 'vue'
import {
  Users,
  Boxes,
  Wrench,
  Building2,
  BadgeDollarSign,
  Languages,
  CalendarDays,
  ClipboardList,
  Factory,
  Radar,
  PackageOpen,
  Ship,
} from '@lucide/vue'
export const moduleIcons: Record<string, Component> = {
  '/customers': Users,
  '/products': Boxes,
  '/tool-materials': Wrench,
  '/supplier-summary': Building2,
  '/quotes': BadgeDollarSign,
  '/dictionaries': Languages,
  '/schedules': CalendarDays,
  '/purchase': ClipboardList,
  '/molding-pos': Factory,
  '/material-alerts': Radar,
  '/outbound': PackageOpen,
  '/shipments': Ship,
}
