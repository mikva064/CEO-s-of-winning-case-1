import type { EventType, Role } from './types'
import { tr } from './i18n'

export interface RoleDef {
  label: string
  who: string
  /** какие события роль видит в паспорте */
  sees: EventType[]
  /** какие события роль вносит */
  adds: EventType[]
  home: string
}

const ALL: EventType[] = ['birth', 'arrival', 'move', 'insemination', 'uzi', 'calving', 'milk', 'treatment', 'vet', 'disposal']

export const ROLES: Record<Role, RoleDef> = {
  zootech: {
    label: tr('Зоотехник'),
    who: tr('Осеменения, УЗИ, отёлы, переводы, выбытие'),
    sees: ['birth', 'arrival', 'move', 'insemination', 'uzi', 'calving', 'milk', 'treatment', 'disposal'],
    adds: ['insemination', 'uzi', 'calving', 'move', 'disposal'],
    home: '/',
  },
  vet: {
    label: tr('Ветврач'),
    who: tr('Лечение, вакцинации, исследования, падёж'),
    sees: ALL,
    adds: ['treatment', 'vet', 'disposal'],
    home: '/',
  },
  operator: {
    label: tr('Оператор'),
    who: tr('Контрольные дойки, отёлы в родильном'),
    sees: ['birth', 'arrival', 'move', 'calving', 'milk', 'treatment'],
    adds: ['milk', 'calving'],
    home: '/',
  },
  manager: {
    label: tr('Руководитель'),
    who: tr('Картина по стаду, все паспорта — просмотр'),
    sees: ALL,
    adds: [],
    home: '/herd',
  },
}

export const EVENT_META: Record<EventType, { label: string; color: string; bg: string }> = {
  birth: { label: tr('Рождение'), color: '#0a8f2a', bg: '#e3f5e7' },
  arrival: { label: tr('Поступление'), color: '#0a8f2a', bg: '#e3f5e7' },
  move: { label: tr('Перевод'), color: '#3d4f66', bg: '#e8eff5' },
  insemination: { label: tr('Осеменение'), color: '#6a4ce2', bg: '#eeeafc' },
  uzi: { label: tr('УЗИ'), color: '#6a4ce2', bg: '#eeeafc' },
  calving: { label: tr('Отёл'), color: '#d0679a', bg: '#fbe9f1' },
  milk: { label: tr('Контрольная дойка'), color: '#0090c8', bg: '#e6f6fd' },
  treatment: { label: tr('Лечение'), color: '#c8364b', bg: '#fbe8eb' },
  vet: { label: tr('Ветмероприятие'), color: '#b97800', bg: '#fdf3dc' },
  disposal: { label: tr('Выбытие'), color: '#0f2440', bg: '#dfe5ec' },
}
