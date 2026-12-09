import React, { useState, useEffect, useCallback, useRef, } from 'react';
import {
  Search, SlidersHorizontal, X, Home, Bed, Bath, Maximize2,
  Camera, Box, ChevronLeft, ChevronRight, MapPin, Phone,
  MessageCircle, Grid3X3, Loader2, Eye, ArrowUpDown, Calendar,
  DollarSign, Video, CheckCircle2, AlertCircle, Tag, Heart, Share2
} from 'lucide-react';
import Card from '../components/Card';
import EmptyState from '../components/EmptyState';
import PublicPrice from '../components/PublicPrice';
import StatusBadge from '../components/StatusBadge';
import { Skeleton, SkeletonCard } from '../components/Skeleton';
import { generateSrcSet, getImageSizes } from '../utils/imageOptimization';
import { isUnpricedListing, publicPriceText } from '../utils/publicPrice';
import { publicManufacturer, publicManufacturerLine } from '../utils/publicManufacturer';
import { getUtmParams } from '../utils/utm';
import { armThankYouConversion, prepareEnhancedConversion, trackEvent } from '../utils/analytics';
import { normalizeOptionalEmail } from '../utils/contactValidation';
import { getJourneyAttribution } from '../utils/attribution';
import {
  getInventoryCategoryRoute,
  INVENTORY_CATEGORY_ROUTES,
  normalizeInventoryClassification,
} from '../utils/inventoryCategoryRoutes';
import {
  applyDocumentHead,
  fallbackListingHeading,
  getCityLanding,
  isHomeListingPath,
  isInventoryDetailPath,
  isPlanPath,
  isPreownedHome,
  listingFloorplanImages,
  listingImageAlt,
  listingPagePhotos,
  listingPath,
  listingShareUrl,
  resolveHomeFromPath,
  rewriteMediaUrl,
  stockId,
  usedHomeMayShowPhoto,
} from '../utils/listingRoutes';
import { staticLcpCoversHero, useStaticLcpCoversHero } from '../utils/staticLcp';
import { catalogKind, countCatalog, formatCatalogCounts } from '../utils/catalogCounts';
import {
  BUSINESS_NAME,
  BUSINESS_PHONE,
  BUSINESS_PHONE_RAW,
  BUSINESS_FULL_ADDRESS,
  BUSINESS_HOURS,
  BUSINESS_CITY,
  BUSINESS_STATE,
} from '../constants';
import StorefrontLinks, { AreasWeServe } from '../components/StorefrontLinks';
import CityLanding from './CityLanding';
import {
  HOME_H1,
  INVENTORY_H1,
  cityShopperSentence,
  listingDocumentTitle,
  listingMetaDescription,
} from '../seoCopy';
import AppointmentHandoffCard from '../components/AppointmentHandoffCard';
import { describeFetchError, extractErrorMessage, responseErrorMessage, safeUserMessage } from '../utils/apiError';

const MATTERPORT_BASE = "https://my.matterport.com/show/?m=";
export const INVENTORY_PAGE_SIZE = 18;

export function matterportTourUrl(home) {
  const id = String(home?.matterport_id || '').trim();
  if (!/^[A-Za-z0-9]+$/.test(id)) return '';
  return `${MATTERPORT_BASE}${id}&play=1`;
}

export function getHomeIdentifier(home) {
  const explicitId = String(home?.home_id ?? '').trim();
  return explicitId || String(home?.id ?? '').trim();
}

// ─── Focus Trap Hook ───
// Traps keyboard focus inside `ref` while the modal is mounted.
// Restores focus to the previously-focused element on unmount.
function useFocusTrap(ref) {
  useEffect(() => {
    const container = ref.current;
    if (!container) return;
    const previouslyFocused = document.activeElement;

    const FOCUSABLE = 'button:not([disabled]),[href],input:not([disabled]),select:not([disabled]),textarea:not([disabled]),[tabindex]:not([tabindex="-1"])';
    const getFocusable = () => Array.from(container.querySelectorAll(FOCUSABLE));

    // Move focus into modal on open
    const firstFocusable = getFocusable()[0];
    if (firstFocusable) firstFocusable.focus();

    const onKeyDown = (e) => {
      if (e.key !== 'Tab') return;
      const focusable = getFocusable();
      if (focusable.length === 0) { e.preventDefault(); return; }
      const first = focusable[0];
      const last = focusable[focusable.length - 1];
      if (e.shiftKey) {
        if (document.activeElement === first) { e.preventDefault(); last.focus(); }
      } else {
        if (document.activeElement === last) { e.preventDefault(); first.focus(); }
      }
    };

    document.addEventListener('keydown', onKeyDown);
    return () => {
      document.removeEventListener('keydown', onKeyDown);
      if (previouslyFocused && previouslyFocused.focus) previouslyFocused.focus();
    };
  }, [ref]);
}

export { trackEvent };

// ─── Sort options ───
const SORT_OPTIONS = [
  { value: 'default', label: 'Default' },
  { value: 'price_low', label: 'Price: Low to High' },
  { value: 'price_high', label: 'Price: High to Low' },
  { value: 'sqft_high', label: 'Largest First' },
  { value: 'sqft_low', label: 'Smallest First' },
  { value: 'beds_high', label: 'Most Bedrooms' },
  { value: 'photos', label: 'Most Photos' },
];

// ─── Reusable utility chains ───
const PILL_BTN =
  'px-4 py-2.5 rounded-md text-sm font-medium transition border border-transparent';
const CHIP_INPUT =
  'px-3 py-2 rounded-md border border-[var(--cp-border)] text-sm bg-[var(--cp-bg-2)] text-[var(--cp-text)] focus:outline-none focus:border-[var(--cp-accent)] focus-visible:ring-2 focus-visible:ring-[var(--cp-accent)] transition';
const FLOORPLAN_TOKENS = ['floorplan', 'floor-plan', 'floor_plan', 'floor-plans', 'floor_plans', 'floor plans'];
const PHOTO_FILENAME_TOKENS = ['bath', 'bed', 'coffee', 'exterior', 'front', 'interior', 'island', 'kitchen', 'living', 'porch', 'room', 'utility'];
const SHORT_PHOTO_FILENAME_TOKENS = ['3d', 'ext', 'int', 'kit'];
const UUID_FILENAME_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

function getFloorplanUrls(home) {
  if (!home) return [];
  return [
    home.floorplan_url,
    home.floor_plan_url,
    ...(Array.isArray(home.floorplan_urls) ? home.floorplan_urls : []),
  ].filter(Boolean);
}

function isManufacturerFloorplanNamespace(url) {
  try {
    return /\/manufacturer\/[^/]+\/floorplan\/[^/]+\//i.test(new URL(url).pathname);
  } catch {
    return /\/manufacturer\/[^/]+\/floorplan\/[^/]+\//i.test(String(url));
  }
}

function looksLikePhotoFilename(filename) {
  const stem = filename.replace(/\.[a-z0-9]+$/i, '');
  if (!stem) return false;
  if (/^\d+$/.test(stem)) return true;
  if (UUID_FILENAME_RE.test(stem)) return true;
  if (/[-_\s]\d+$/.test(stem)) return true;
  const parts = stem.split(/[^a-z0-9]+/).filter(Boolean);
  if (parts.some(part => SHORT_PHOTO_FILENAME_TOKENS.includes(part))) return true;
  return PHOTO_FILENAME_TOKENS.some(token => stem.includes(token));
}

function looksLikeBareModelFloorplan(url, filename) {
  return isManufacturerFloorplanNamespace(url)
    && /\.(jpe?g|png|webp)$/i.test(filename)
    && !looksLikePhotoFilename(filename)
    && /[a-z]/i.test(filename);
}

function isFloorplanImage(url, floorplanUrls = []) {
  if (!url) return false;
  const normalized = String(url).trim().replace(/\/$/, '');
  if (floorplanUrls.some(fp => fp && String(fp).trim().replace(/\/$/, '') === normalized)) {
    return true;
  }
  const filename = decodeURIComponent(String(url).split('/').pop()?.split('?')[0] || '').toLowerCase();
  return filename.endsWith('.pdf')
    || FLOORPLAN_TOKENS.some(token => filename.includes(token))
    || looksLikeBareModelFloorplan(url, filename);
}

// Filenames that positively identify a real photograph of the home, split by
// what the shot actually shows. `isFloorplanImage` can only reject what it
// RECOGNIZES as a floorplan, and it recognizes floorplans by URL namespace and
// filename token. Two real sources slip through it:
//   * seeded heroes at tho-inventory-assets/inventory/<id>/hero.jpg, which live
//     outside the manufacturer floorplan namespace and are named "hero" — four
//     listed homes had a floorplan DRAWING as their card image this way; and
//   * bare names like "1.jpg" inside the floorplan namespace, which
//     `looksLikePhotoFilename` accepts because /^\d+$/ reads as a photo index.
// So rather than trying to reject harder (and risk hiding real photos), rank:
// a shot we can positively identify always leads an unidentifiable one.
const EXTERIOR_PHOTO_TOKENS = ['ext', 'exterior', 'front'];
const INTERIOR_PHOTO_TOKENS = [
  'int', 'interior', 'kit', 'kitchen', 'living', 'bed', 'bath',
  'room', 'porch', 'island', 'utility', 'coffee',
];

function photoFilename(url) {
  return decodeURIComponent(String(url).split('/').pop()?.split('?')[0] || '').toLowerCase();
}

function photoStem(filename) {
  return filename.replace(/\.[^.]+$/i, '');
}

// Category labels still store the filename the feed originally published.
// An exact filename wins. A different extension is accepted only when one
// gallery photo has that stem, so 5.jpg can resolve to the repaired 5.png
// and cannot land on 15.png, 10.jpg, or an ambiguous pair.
export function matchCategoryPhoto(label, photos) {
  const rewritten = rewriteMediaUrl(label);
  const wantedFile = photoFilename(rewritten);
  const wantedStem = photoStem(wantedFile);
  const list = Array.isArray(photos) ? photos : [];
  const exact = list.find((url) => photoFilename(url) === wantedFile);
  if (exact) return exact;
  if (!wantedStem) return '';
  const stemMatches = list.filter((url) => photoStem(photoFilename(url)) === wantedStem);
  return stemMatches.length === 1 ? stemMatches[0] : '';
}

function hasToken(filename, tokens) {
  const parts = filename.replace(/\.[a-z0-9]+$/i, '').split(/[^a-z0-9]+/).filter(Boolean);
  return tokens.some(token => parts.includes(token) || filename.includes(token));
}

// 0 = exterior (a picture OF THE HOUSE — what a shopper expects on a card),
// 1 = identifiable interior, 2 = unidentifiable (bare/seeded "hero" names).
export function listingPhotoRank(url) {
  const filename = photoFilename(url);
  if (hasToken(filename, EXTERIOR_PHOTO_TOKENS)) return 0;
  if (hasToken(filename, INTERIOR_PHOTO_TOKENS)) return 1;
  return 2;
}

function getListingPhotos(home, { ranked = false } = {}) {
  if (!home) return [];
  const floorplanUrls = getFloorplanUrls(home);
  const used = isPreownedHome(home);
  // Used homes ignore gallery_images: that list is where catalog and other
  // units' shots get mixed in. Only this home's own photo fields count.
  const candidates = used
    ? [
      home.image_url,
      home.hero_image,
      ...(Array.isArray(home.real_photos) ? home.real_photos : []),
    ]
    : [
      home.image_url,
      ...(Array.isArray(home.real_photos) ? home.real_photos : []),
      ...(Array.isArray(home.gallery_images) ? home.gallery_images : []),
    ];
  const photos = candidates
    .map((photo) => rewriteMediaUrl(photo))
    .filter((photo, index, values) => (
      photo
      && values.indexOf(photo) === index
      && !isFloorplanImage(photo, floorplanUrls)
      && usedHomeMayShowPhoto(photo, home)
    ));
  // Other surfaces keep curated order until they support candidate fallback.
  if (!ranked) return photos;
  // Stable sort: ordering within a rank is preserved, so a curated gallery
  // order still holds among photos of the same kind.
  return photos
    .map((photo, index) => ({ photo, index, rank: listingPhotoRank(photo) }))
    .sort((a, b) => (a.rank - b.rank) || (a.index - b.index))
    .map(entry => entry.photo);
}

function getHomeImage(home) {
  return getListingPhotos(home)[0] || listingFloorplanImages(home)[0] || '';
}

function cardImageIsFloorplan(home) {
  return !getListingPhotos(home)[0] && Boolean(listingFloorplanImages(home)[0]);
}

function displayPrice(home) {
  return publicPriceText(home);
}

// Price per square foot, formatted as "$NN/sqft" (rounded to nearest dollar).
// Returns '' when either input is missing/non-positive so callers can render
// nothing — this is intentionally a pure helper so it can be unit-tested.
export function pricePerSqft(priceValue, sqft) {
  const price = Number(priceValue);
  const area = Number(sqft);
  if (!price || price <= 0 || !area || area <= 0) return '';
  return `$${Math.round(price / area).toLocaleString()}/sqft`;
}

function getAvailabilityKind(home) {
  return catalogKind(home);
}

const LEGACY_INVENTORY_ALIASES = {
  // The legacy WordPress site exposes The Nassau as inventory id 42155, while
  // the current production seed uses a local id for the same public home.
  42155: ['tho-2024-001', 'nassau'],
};

function normalizeInventoryText(value) {
  return String(value || '').toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim();
}

function getLegacyInventoryIntent(pathname) {
  const path = String(pathname || '');
  const detailMatch = path.match(/\/inventory-detail\/(\d+)/i);
  if (detailMatch) return { id: detailMatch[1], intent: 'detail' };
  const planMatch = path.match(/\/plan\/(\d+)/i);
  if (planMatch) return { id: planMatch[1], intent: 'detail' };
  const quoteCardMatch = path.match(/\/quote\/inventory\/\d+\/(\d+)/i);
  if (quoteCardMatch) return { id: quoteCardMatch[1], intent: 'quote' };
  const quoteDetailMatch = path.match(/\/quote\/inventory\/(\d+)\/dealer\/\d+/i);
  if (quoteDetailMatch) return { id: quoteDetailMatch[1], intent: 'quote' };
  return null;
}

function resolveLegacyHome(homes, legacyId) {
  const aliases = LEGACY_INVENTORY_ALIASES[legacyId] || [];
  const wanted = [legacyId, ...aliases].map(normalizeInventoryText).filter(Boolean);
  return homes.find(home => {
    const id = normalizeInventoryText(home.id);
    const legacyInventoryId = normalizeInventoryText(home.legacy_inventory_id);
    const legacyPlanId = normalizeInventoryText(home.legacy_plan_id);
    const name = normalizeInventoryText(home.model_name);
    return wanted.some(value => (
      id === value || legacyInventoryId === value || legacyPlanId === value || name.includes(value)
    ));
  });
}

function InventoryMetric({ icon, label, value, detail, tone = 'accent' }) {
  const toneMap = {
    accent: 'text-[var(--cp-accent)] bg-[var(--cp-accent-dim)]',
    blue: 'text-[var(--cp-secondary)] bg-[var(--cp-secondary-dim)]',
    warn: 'text-[var(--cp-warn)] bg-[var(--tho-warning-light)]',
  };
  const Icon = icon;
  return (
    <div className="rounded-md border border-[var(--cp-border)] bg-[var(--cp-panel)] px-4 py-3">
      <div className="flex items-center gap-2">
        <span className={`inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-md ${toneMap[tone]}`}>
          <Icon size={16} aria-hidden="true" />
        </span>
        <div className="min-w-0">
          <div className="font-mono text-xl font-bold text-[var(--cp-text)]">{value}</div>
          <div className="text-xs font-semibold leading-snug text-[var(--cp-text)]">{label}</div>
          {detail ? <div className="text-xs leading-snug text-[var(--cp-text-secondary)]">{detail}</div> : null}
        </div>
      </div>
    </div>
  );
}

function CatalogSearch({ searchQuery, setSearchQuery }) {
  return (
    <div className="mt-5 max-w-2xl rounded-lg border border-[var(--cp-border-light)] bg-[var(--cp-panel)] p-2 shadow-[0_18px_50px_rgba(0,0,0,0.32)]">
      <div className="flex items-center gap-2 rounded-md bg-[var(--cp-bg-2)] px-4 py-3">
        <Search size={20} className="flex-shrink-0 text-[var(--cp-accent)]" aria-hidden="true" />
        <input
          type="text"
          aria-label="Search homes"
          value={searchQuery}
          onChange={(e) => setSearchQuery(e.target.value)}
          placeholder="Search by model, manufacturer, beds, baths, type..."
          className="min-h-11 min-w-0 flex-1 bg-transparent text-base text-[var(--cp-text)] focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--cp-accent)] placeholder:text-[var(--cp-muted)]"
        />
        {searchQuery && (
          <button type="button" onClick={() => setSearchQuery('')} aria-label="Clear search" className="inline-flex min-h-11 min-w-11 flex-shrink-0 items-center justify-center rounded-md text-[var(--cp-text)] hover:text-[var(--cp-accent)] focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--cp-accent)]">
            <X size={18} aria-hidden="true" />
          </button>
        )}
      </div>
    </div>
  );
}

const HERO_ACTION =
  'inline-flex min-h-11 items-center justify-center gap-2 rounded-md px-4 py-3 text-sm font-semibold no-underline focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--cp-bg)]';

function CatalogActions({ onAskTex, variant = 'all' }) {
  const talk = onAskTex ? (
    <button
      type="button"
      onClick={() => onAskTex("I'm looking for a new home. What do you recommend?")}
      className={`${HERO_ACTION} bg-[var(--cp-accent)] font-bold text-[var(--cp-bg)] transition hover:bg-[var(--cp-accent-hot)] ${variant === 'all' ? 'col-span-2 sm:col-span-1' : ''}`}
    >
      <MessageCircle size={18} aria-hidden="true" /> Talk to Tex
    </button>
  ) : null;
  const call = (
    <a
      href={`tel:${BUSINESS_PHONE_RAW}`}
      className={`${HERO_ACTION} border border-[var(--cp-border-light)] bg-[var(--cp-panel)] text-[var(--cp-text)] transition hover:border-[var(--cp-secondary)] hover:text-[var(--cp-secondary)]`}
      aria-label={`Call ${BUSINESS_PHONE}`}
    >
      <Phone size={18} aria-hidden="true" /> Call
    </a>
  );
  const text = (
    <a
      href={smsHref(null)}
      className={`${HERO_ACTION} border border-[var(--cp-border-light)] bg-[var(--cp-panel)] text-[var(--cp-text)] transition hover:border-[var(--cp-secondary)] hover:text-[var(--cp-secondary)]`}
      aria-label={`Text ${BUSINESS_PHONE}`}
    >
      <MessageCircle size={18} aria-hidden="true" /> Text
    </a>
  );
  const financing = (
    <a
      href="/financing"
      className={`${HERO_ACTION} bg-[var(--cp-cta-green)] text-white focus-visible:outline-white ${variant === 'all' ? 'col-span-2 sm:col-span-1' : ''}`}
    >
      <DollarSign size={18} aria-hidden="true" /> Ask about financing
    </a>
  );
  if (variant === 'lead') {
    return (
      <div className="mt-5 grid grid-cols-1 gap-2 sm:grid-cols-2">
        {call}
        {talk}
      </div>
    );
  }
  if (variant === 'more') {
    return (
      <div className="mt-4 grid grid-cols-1 gap-2 sm:grid-cols-2">
        {text}
        {financing}
      </div>
    );
  }
  return (
    <div className="mt-5 grid grid-cols-2 gap-2 sm:flex sm:flex-wrap sm:gap-3">
      {talk}
      {call}
      {text}
      {financing}
    </div>
  );
}

function hasStaticLcpImage() {
  return staticLcpCoversHero();
}

function listingHref(home) {
  return listingPath(home) || '';
}

function smsHref(home) {
  const name = home?.model_name ? ` the ${home.model_name}` : ' a home';
  const body = `Hi, I'm interested in${name} at ${BUSINESS_NAME}.`;
  return `sms:${BUSINESS_PHONE_RAW}?&body=${encodeURIComponent(body)}`;
}

const LISTING_CTA =
  'inline-flex min-h-11 items-center justify-center gap-1.5 rounded-md px-2 py-2.5 text-sm font-semibold';

function ListingSummary({ home, onApply, onGetPrice }) {
  const specs = home?.specs || {};
  const facts = [
    specs.beds ? `${specs.beds} bed` : null,
    specs.baths ? `${specs.baths} bath` : null,
    specs.sq_ft ? `${Number(specs.sq_ft).toLocaleString()} sq ft` : null,
  ].filter(Boolean);
  return (
    <section
      aria-label="Price and next steps"
      className="tho-listing-summary mt-4 w-full min-w-0 max-w-xl rounded-lg border border-white/50 bg-[var(--cp-panel)] p-4 text-[var(--cp-text)] shadow-[0_18px_50px_rgba(0,0,0,0.32)] lg:hidden"
    >
      <p className="text-3xl font-bold leading-tight text-[var(--cp-accent)]"><PublicPrice home={home} /></p>
      {facts.length > 0 && (
        <p className="mt-2 text-sm text-[var(--cp-text-secondary)]">{facts.join(' · ')}</p>
      )}
      <div className="mt-4">
        <ListingActions home={home} onApply={onApply} onGetPrice={onGetPrice} />
      </div>
    </section>
  );
}

function ListingActions({ home, onApply, onGetPrice }) {
  return (
    <div className="tho-listing-ctas space-y-2">
      <div className="grid grid-cols-3 gap-2">
        <a
          href={`tel:${BUSINESS_PHONE_RAW}`}
          className={`${LISTING_CTA} bg-[var(--cp-secondary)] text-white no-underline`}
          aria-label={`Call ${BUSINESS_PHONE}`}
        >
          <Phone size={16} aria-hidden="true" /> Call
        </a>
        <a
          href={smsHref(home)}
          className={`${LISTING_CTA} border border-[var(--cp-border)] bg-white text-[var(--cp-text)] no-underline`}
          aria-label={`Text ${BUSINESS_PHONE}`}
        >
          <MessageCircle size={16} aria-hidden="true" /> Text
        </a>
        <button
          type="button"
          onClick={(event) => { event.stopPropagation(); onApply?.(); }}
          className={`${LISTING_CTA} bg-[var(--cp-cta-green)] text-white`}
          aria-label="Ask about financing"
        >
          <DollarSign size={16} aria-hidden="true" /> Ask
        </button>
      </div>
      {onGetPrice && (
        <button
          type="button"
          onClick={(event) => { event.stopPropagation(); onGetPrice(); }}
          className="inline-flex min-h-11 w-full items-center justify-center gap-1.5 rounded-md bg-[var(--cp-accent)] px-3 py-2.5 text-center text-sm font-semibold text-[var(--cp-bg)]"
        >
          Check Price & Availability
        </button>
      )}
    </div>
  );
}

function FeaturedHomeSpotlight({ home, onClick, onGetPrice, onApply }) {
  if (!home) return null;
  const specs = home.specs || {};
  const maker = publicManufacturerLine(home.manufacturer, 'Texas Home Outlet');
  const staticLcp = hasStaticLcpImage();
  const image = getHomeImage(home);
  const href = listingHref(home);
  return (
    <div className="overflow-hidden rounded-lg border border-[var(--cp-border-light)] bg-[var(--cp-panel)] shadow-[0_20px_60px_rgba(0,0,0,0.35)]">
      <a
        href={href || undefined}
        onClick={(event) => {
          if (!href) event.preventDefault();
          onClick?.(event);
        }}
        className="group block w-full text-left"
      >
        <div className="relative h-[260px] overflow-hidden bg-[var(--cp-bg-2)]">
          <SinglePhoto
            url={image}
            alt={listingImageAlt(home, image, 1, 1, { floorplan: cardImageIsFloorplan(home) })}
            className={cardImageIsFloorplan(home)
              ? 'h-full w-full object-contain bg-white'
              : 'h-full w-full object-cover transition duration-500 group-hover:scale-105'}
            imgProps={{
              width: 1200,
              height: 800,
              loading: staticLcp ? 'lazy' : 'eager',
              fetchPriority: staticLcp ? 'low' : 'high',
              decoding: 'async',
              sizes: getImageSizes('featured-spotlight'),
            }}
            fallback={(
              <div className="flex flex-col h-full items-center justify-center gap-3 bg-[var(--cp-bg-2)]">
                <Camera size={48} className="text-[var(--cp-faint)]" />
                <span className="text-sm font-semibold text-[var(--cp-muted)] uppercase tracking-wider">Photos Coming Soon</span>
              </div>
            )}
          />
          <div className="absolute inset-x-0 bottom-0 bg-gradient-to-t from-black/85 to-transparent p-4">
            <div className="mb-2 inline-flex items-center gap-1.5 rounded-md bg-[var(--cp-accent)] px-2.5 py-1 text-[11px] font-bold uppercase text-[var(--cp-bg)]">
              <CheckCircle2 size={12} />
              Featured home
            </div>
            <h2 className="text-xl font-bold text-white">{home.model_name}</h2>
            {maker ? (
              <p className="text-sm text-white/75">{maker}</p>
            ) : null}
          </div>
        </div>
      </a>
      <div className="space-y-4 p-4">
        <div className="flex items-start justify-between gap-3">
          <div className="font-mono text-2xl font-bold text-[var(--cp-accent)]">
            {displayPrice(home)}
          </div>
          <StatusBadge status={home.status} kind="home" size="md" />
        </div>
        <div className="grid grid-cols-3 gap-2 text-center text-sm">
          <div className="rounded-md bg-[var(--cp-bg-2)] p-2 text-[var(--cp-text-secondary)]">
            <Bed size={15} className="mx-auto mb-1 text-[var(--cp-muted)]" />
            {specs.beds || '-'} bed
          </div>
          <div className="rounded-md bg-[var(--cp-bg-2)] p-2 text-[var(--cp-text-secondary)]">
            <Bath size={15} className="mx-auto mb-1 text-[var(--cp-muted)]" />
            {specs.baths || '-'} bath
          </div>
          <div className="rounded-md bg-[var(--cp-bg-2)] p-2 text-[var(--cp-text-secondary)]">
            <Maximize2 size={15} className="mx-auto mb-1 text-[var(--cp-muted)]" />
            {specs.sq_ft ? specs.sq_ft.toLocaleString() : '-'} sqft
          </div>
        </div>
        <a
          href={href || undefined}
          onClick={(event) => {
            if (!href) event.preventDefault();
            onClick?.(event);
          }}
          className="inline-flex min-h-11 w-full items-center justify-center gap-2 rounded-md border border-[var(--cp-border-light)] px-3 py-2 text-sm font-semibold text-[var(--cp-text)] no-underline transition hover:border-[var(--cp-secondary)] hover:text-[var(--cp-secondary)]"
        >
          <Eye size={15} />
          Details
        </a>
        <ListingActions home={home} onApply={onApply} onGetPrice={onGetPrice} />
      </div>
    </div>
  );
}

// Admin-only inventory analytics panel. Renders only for authenticated
// admins. Uses /api/admin/inventory/analytics (gated server-side by
// require_admin); the httpOnly cookie is sent automatically.
function AdminInventoryPanel({ enabled }) {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);

  useEffect(() => {
    if (!enabled) {
      setData(null);
      setError(null);
      setLoading(false);
      return;
    }
    let alive = true;
    setLoading(true);
    fetch('/api/admin/inventory/analytics', { credentials: 'same-origin' })
      .then(r => r.json())
      .then(d => { if (alive && d?.success) setData(d); })
      .catch(e => { if (alive) setError(describeFetchError(e, 'load inventory analytics')); })
      .finally(() => { if (alive) setLoading(false); });
    return () => { alive = false; };
  }, [enabled]);

  if (!data && !loading) return null;

  const fmtMoney = (n) => n == null ? '—' : `$${Math.round(n).toLocaleString()}`;

  return (
    <div style={{
      maxWidth: 1200, margin: '12px auto', padding: 16,
      background: 'var(--cp-panel)', border: '1px solid var(--cp-border)', borderRadius: 8,
    }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', marginBottom: 12 }}>
        <div style={{ fontSize: 12, fontWeight: 700, textTransform: 'uppercase', letterSpacing: 1, color: 'var(--cp-accent)' }}>
          Inventory Analytics (admin)
        </div>
        <div style={{ fontSize: 10, color: 'var(--cp-faint)' }}>cached 5m</div>
      </div>
      {loading && <div style={{ fontSize: 12, color: 'var(--cp-muted)' }}>Loading...</div>}
      {error && <div style={{ fontSize: 12, color: 'var(--cp-danger)' }}>Error: {error}</div>}
      {data && (
        <>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(140px, 1fr))', gap: 12, marginBottom: 12 }}>
            {[
              { label: 'Total', value: data.totals?.total },
              { label: 'Available', value: data.totals?.available, color: '#22c55e' },
              { label: 'Pending', value: data.totals?.pending, color: '#f59e0b' },
              { label: 'Reserved', value: data.totals?.reserved, color: '#3b82f6' },
              { label: 'Sold (30d)', value: data.totals?.sold_last_30d, color: '#8b5cf6' },
              { label: 'Median Price', value: fmtMoney(data.median_sale_price), color: '#06b6d4' },
              { label: 'Median Days On Lot', value: data.median_time_on_lot_days, color: '#14b8a6' },
            ].map(m => (
              <div key={m.label} style={{ background: 'var(--cp-bg-2)', border: '1px solid var(--cp-border)', borderRadius: 6, padding: '8px 12px' }}>
                <div style={{ fontSize: 10, color: 'var(--cp-muted)', textTransform: 'uppercase', letterSpacing: 0.5 }}>{m.label}</div>
                <div style={{ fontSize: 18, fontWeight: 700, color: m.color || '#222', marginTop: 2 }}>
                  {m.value ?? '—'}
                </div>
              </div>
            ))}
          </div>

          {data.by_manufacturer?.length > 0 && (
            <div>
              <div style={{ fontSize: 11, color: 'var(--cp-muted)', marginBottom: 6, fontWeight: 600 }}>By Manufacturer</div>
              <div style={{ display: 'grid', gridTemplateColumns: '2fr 1fr 1fr 1fr 1fr', fontSize: 11, color: 'var(--cp-muted)', padding: '4px 8px', borderBottom: '1px solid var(--cp-border)' }}>
                <span>Manufacturer</span>
                <span style={{ textAlign: 'right' }}>Total</span>
                <span style={{ textAlign: 'right' }}>Available</span>
                <span style={{ textAlign: 'right' }}>Sold</span>
                <span style={{ textAlign: 'right' }}>Median Price</span>
              </div>
              {data.by_manufacturer.slice(0, 12).map(m => (
                <div key={m.manufacturer} style={{ display: 'grid', gridTemplateColumns: '2fr 1fr 1fr 1fr 1fr', fontSize: 12, padding: '4px 8px', borderBottom: '1px solid var(--cp-border)' }}>
                  <span style={{ color: 'var(--cp-text)', fontWeight: 500 }}>{m.manufacturer}</span>
                  <span style={{ textAlign: 'right' }}>{m.count}</span>
                  <span style={{ textAlign: 'right', color: '#22c55e' }}>{m.available}</span>
                  <span style={{ textAlign: 'right', color: '#8b5cf6' }}>{m.sold}</span>
                  <span style={{ textAlign: 'right' }}>{fmtMoney(m.median_price)}</span>
                </div>
              ))}
            </div>
          )}
        </>
      )}
    </div>
  );
}


export default function InventoryBrowse({
  adminAuthed = false,
  onAskTex,
  onCreateAd,
  onBookAppointment,
  onLeadSubmitted,
  pathname,
}) {
  // False once the server hero errors or never loads, so the original
  // photo can paint instead of leaving the page on a broken image.
  const staticLcp = useStaticLcpCoversHero();
  const currentPath = pathname ?? (typeof window !== 'undefined' ? window.location.pathname : '/');
  const routeCategory = getInventoryCategoryRoute(currentPath);
  const cityLanding = getCityLanding(currentPath);
  const onHomeListing = isHomeListingPath(currentPath);
  const onPlanListing = isPlanPath(currentPath);
  const onLegacyDetail = isInventoryDetailPath(currentPath);
  const [homes, setHomes] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [searchQuery, setSearchQuery] = useState('');
  const [selectedHome, setSelectedHome] = useState(null);
  const [activePhotoIndex, setActivePhotoIndex] = useState(0);
  const [activeCategory, setActiveCategory] = useState('all');
  const [showTour, setShowTour] = useState(false);
  const [sortBy, setSortBy] = useState('default');
  const [visibleHomeCount, setVisibleHomeCount] = useState(INVENTORY_PAGE_SIZE);

  // Filters
  const [filters, setFilters] = useState({
    status: '',
    beds: '',
    baths: '',
    minPrice: '',
    maxPrice: '',
    classification: routeCategory?.classification || '',
    hasTour: false,
  });
  const [showFilters, setShowFilters] = useState(false);

  // Lead capture form
  const [showLeadForm, setShowLeadForm] = useState(false);
  const [leadFormHome, setLeadFormHome] = useState(null);
  const [leadFormType, setLeadFormType] = useState('tour'); // 'tour' | 'price'
  const legacyRouteHandledRef = useRef(false);
  const deepLinkHandledRef = useRef(false);

  // ─── Favorites ───
  // Customers can save homes; persisted to localStorage so the list survives
  // reloads. `showFavoritesOnly` filters the grid to saved homes only.
  const [favorites, setFavorites] = useState(() => {
    if (typeof window === 'undefined') return new Set();
    try {
      const raw = window.localStorage.getItem('tho_favorites');
      return new Set(Array.isArray(JSON.parse(raw)) ? JSON.parse(raw) : []);
    } catch {
      return new Set();
    }
  });
  const [showFavoritesOnly, setShowFavoritesOnly] = useState(false);

  useEffect(() => {
    if (typeof window === 'undefined') return;
    try {
      window.localStorage.setItem('tho_favorites', JSON.stringify([...favorites]));
    } catch {
      // localStorage may be unavailable (private mode); favorites are best-effort.
    }
  }, [favorites]);

  const toggleFavorite = useCallback((id) => {
    if (id == null) return;
    setFavorites((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }, []);

  const fetchInventory = useCallback(async () => {
    try {
      setLoading(true);
      setError(null);  // clear any stale error so "Try Again" can recover
      const resp = await fetch('/api/marketing/inventory-context', { cache: 'no-cache' });
      if (!resp.ok) {
        setError(await responseErrorMessage(resp, { context: 'load inventory' }));
        return;
      }
      const data = await resp.json();
      if (data.success === false) {
        setError(safeUserMessage(extractErrorMessage(data), 'Failed to load inventory. Please try again.'));
        return;
      }
      setHomes((data.homes || []).map(home => ({
        ...home,
        classification: normalizeInventoryClassification(home.classification),
      })));
    } catch (err) {
      setError(describeFetchError(err, 'load inventory'));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    fetchInventory();
  }, [fetchInventory]);

  // Enhanced search — matches name, manufacturer, features, classification, specs
  const matchesSearch = (home, q) => {
    const query = q.toLowerCase();
    const name = (home.model_name || '').toLowerCase();
    const mfr = (home.manufacturer || '').toLowerCase();
    const classification = normalizeInventoryClassification(home.classification).toLowerCase();
    const availability = `${home.status || ''} ${home.availability_label || ''} ${getAvailabilityKind(home)}`.toLowerCase();
    const features = (home.features || []).join(' ').toLowerCase();
    const dims = (home.specs?.dimensions || '').toLowerCase();
    const beds = String(home.specs?.beds || '');
    const baths = String(home.specs?.baths || '');

    return (
      name.includes(query) ||
      mfr.includes(query) ||
      classification.includes(query) ||
      availability.includes(query) ||
      features.includes(query) ||
      dims.includes(query) ||
      (query.match(/^\d+\s*bed/) && beds === query.match(/^(\d+)/)[1]) ||
      (query.match(/^\d+\s*bath/) && baths === query.match(/^(\d+)/)[1]) ||
      (query === 'single wide' && classification === 'single wide') ||
      (query === 'double wide' && classification === 'double wide') ||
      (query === 'park model' && name.includes('park model')) ||
      (query === '3d tour' && !!home.matterport_id)
    );
  };

  // A category landing page must stay category-consistent across the hero,
  // metrics, grid, and Clear All behavior — not only its initial filter state.
  const routeHomes = routeCategory
    ? homes.filter(home => (
      normalizeInventoryClassification(home.classification) === routeCategory.classification
    ))
    : homes;

  // Filter and search logic
  const filteredHomes = routeHomes.filter(home => {
    if (showFavoritesOnly && !favorites.has(home.id)) return false;
    if (searchQuery && !matchesSearch(home, searchQuery)) return false;
    if (filters.status && getAvailabilityKind(home) !== filters.status) return false;
    if (filters.hasTour && !home.matterport_id) return false;
    if (filters.beds) {
      const beds = home.specs?.beds || 0;
      if (beds < parseInt(filters.beds)) return false;
    }
    if (filters.baths) {
      const baths = home.specs?.baths || 0;
      if (baths < parseInt(filters.baths)) return false;
    }
    if (filters.minPrice) {
      const price = home.price_value || 0;
      if (price > 0 && price < parseFloat(filters.minPrice)) return false;
    }
    if (filters.maxPrice) {
      const price = home.price_value || 0;
      if (price > 0 && price > parseFloat(filters.maxPrice)) return false;
    }
    if (filters.classification) {
      if (
        normalizeInventoryClassification(home.classification)
        !== normalizeInventoryClassification(filters.classification)
      ) return false;
    }
    return true;
  });

  // Sort
  const sortedHomes = [...filteredHomes].sort((a, b) => {
    const priceA = a.price_value || 0;
    const priceB = b.price_value || 0;
    const sqftA = a.specs?.sq_ft || 0;
    const sqftB = b.specs?.sq_ft || 0;
    const bedsA = a.specs?.beds || 0;
    const bedsB = b.specs?.beds || 0;
    const photosA = getListingPhotos(a).length;
    const photosB = getListingPhotos(b).length;

    switch (sortBy) {
      case 'price_low':
        if (!priceA && !priceB) return 0;
        if (!priceA) return 1;
        if (!priceB) return -1;
        return priceA - priceB;
      case 'price_high':
        if (!priceA && !priceB) return 0;
        if (!priceA) return 1;
        if (!priceB) return -1;
        return priceB - priceA;
      case 'sqft_high': return sqftB - sqftA;
      case 'sqft_low': return sqftA - sqftB;
      case 'beds_high': return bedsB - bedsA;
      case 'photos': return photosB - photosA;
      default: return 0;
    }
  });

  // Rendering the entire orderable catalog creates a ~15k-node DOM and makes
  // every shopper pay the layout/image-observer cost for hundreds of cards.
  // Search and filtering still operate on the complete catalog; only the
  // presentation is progressively disclosed in useful, accessible batches.
  const visibleHomes = sortedHomes.slice(0, visibleHomeCount);
  const hiddenHomeCount = Math.max(0, sortedHomes.length - visibleHomes.length);

  useEffect(() => {
    setVisibleHomeCount(INVENTORY_PAGE_SIZE);
  }, [
    searchQuery,
    sortBy,
    filters.status,
    filters.beds,
    filters.baths,
    filters.minPrice,
    filters.maxPrice,
    filters.classification,
    filters.hasTour,
    showFavoritesOnly,
  ]);

  const clearFilters = () => {
    setFilters({
      status: '',
      beds: '',
      baths: '',
      minPrice: '',
      maxPrice: '',
      classification: routeCategory?.classification || '',
      hasTour: false,
    });
    setSearchQuery('');
    setSortBy('default');
  };

  const activeFilterCount = Object.entries(filters).filter(([key, value]) => (
    value !== ''
      && value !== false
      && !(key === 'classification' && routeCategory && value === routeCategory.classification)
  )).length + (searchQuery ? 1 : 0);
  const hasActiveFilters = activeFilterCount > 0;

  // Photo helpers for detail modal.
  //
  // After PR #43 (`feat/inventory-photo-classification`), the backend
  // guarantees:
  //   - `image_url` is a non-floorplan exterior URL (or empty string).
  //   - `real_photos` lists exteriors first, then floorplans appended.
  //   - `floorplan_url` / `floor_plan_url` is its own dedicated field.
  //
  // For the Photos gallery we want exteriors only — floorplans live in
  // their own dedicated "Floorplan" tab. We exclude both spellings of the
  // floorplan URL from the gallery so the user never sees a floorplan
  // mixed in with the listing photos.
  const getPhotosForCategory = useCallback((home) => {
    if (!home) return [];
    const allPhotos = getListingPhotos(home);

    if (activeCategory === 'all' || !home.image_categories) return allPhotos;

    const catFiles = home.image_categories[activeCategory] || [];
    if (catFiles.length === 0) return allPhotos;

    return catFiles.map((f) => {
      const rewritten = rewriteMediaUrl(f);
      if (rewritten.startsWith('http')) return rewritten;
      return matchCategoryPhoto(rewritten, allPhotos) || rewritten;
    }).filter((url) => (
      url
      && usedHomeMayShowPhoto(url, home)
      && !isFloorplanImage(url, getFloorplanUrls(home))
    ));
  }, [activeCategory]);

  const openDetail = useCallback((home, options = {}) => {
    const tour = options.tour === true && !!home?.matterport_id;
    setSelectedHome(home);
    setActivePhotoIndex(0);
    setActiveCategory('all');
    setShowTour(tour);
    trackEvent('home_viewed', { home: home.model_name, home_id: getHomeIdentifier(home), status: home.status });
    if (tour) trackEvent('tour_opened', { home: home.model_name, home_id: getHomeIdentifier(home) });
  }, []);

  const closeDetail = useCallback(() => {
    setSelectedHome(null);
    setActivePhotoIndex(0);
    setActiveCategory('all');
    setShowTour(false);
  }, []);

  const photos = getPhotosForCategory(selectedHome);

  const nextPhoto = useCallback(() => {
    if (photos.length > 0) {
      setActivePhotoIndex((prev) => (prev + 1) % photos.length);
    }
  }, [photos.length]);

  const prevPhoto = useCallback(() => {
    if (photos.length > 0) {
      setActivePhotoIndex((prev) => (prev - 1 + photos.length) % photos.length);
    }
  }, [photos.length]);

  // Keyboard navigation
  useEffect(() => {
    if (!selectedHome) return;
    const handler = (e) => {
      if (e.key === 'ArrowRight') nextPhoto();
      else if (e.key === 'ArrowLeft') prevPhoto();
      else if (e.key === 'Escape') closeDetail();
    };
    window.addEventListener('keydown', handler);
    return () => window.removeEventListener('keydown', handler);
  }, [closeDetail, nextPhoto, prevPhoto, selectedHome]);

  useEffect(() => {
    setActivePhotoIndex(0);
  }, [activeCategory]);

  // Lead capture handlers
  const openLeadForm = useCallback((home, type) => {
    setLeadFormHome(home);
    setLeadFormType(type);
    setShowLeadForm(true);
    trackEvent('lead_form_opened', { home: home.model_name, home_id: getHomeIdentifier(home), type });
  }, []);

  const pathListingHome = onHomeListing
    ? resolveHomeFromPath(homes, currentPath)
    : (onPlanListing || onLegacyDetail)
      ? resolveLegacyHome(homes, getLegacyInventoryIntent(currentPath)?.id)
      : null;

  useEffect(() => {
    if (legacyRouteHandledRef.current || loading || homes.length === 0) return;
    const intent = getLegacyInventoryIntent(window.location.pathname);
    if (!intent) return;
    const home = resolveLegacyHome(homes, intent.id);
    if (!home) return;

    legacyRouteHandledRef.current = true;
    setSearchQuery('');
    if (intent.intent === 'quote') {
      openDetail(home);
      openLeadForm(home, 'price');
    }
  }, [homes, loading, openDetail, openLeadForm]);

  useEffect(() => {
    if (!pathListingHome) return;
    const specs = pathListingHome.specs || {};
    const descBits = [
      specs.beds ? `${specs.beds} bed` : null,
      specs.baths ? `${specs.baths} bath` : null,
      specs.dimensions,
      pathListingHome.manufacturer,
      publicPriceText(pathListingHome),
    ].filter(Boolean);
    const sharePhotos = listingPagePhotos(pathListingHome);
    const floorplan = pathListingHome.floorplan_url || pathListingHome.floor_plan_url || '';
    const shareImage = sharePhotos.find((url) => url && url !== floorplan) || '';
    applyDocumentHead({
      title: listingDocumentTitle(pathListingHome.model_name),
      description: listingMetaDescription(pathListingHome.model_name, descBits),
      canonicalPath: listingPath(pathListingHome) || currentPath,
      image: shareImage || '/og-card.png',
      robots: 'index,follow',
    });
  }, [pathListingHome, currentPath]);

  useEffect(() => {
    if (!cityLanding) return;
    applyDocumentHead({
      title: cityLanding.title,
      description: cityLanding.description,
      canonicalPath: cityLanding.path,
      robots: 'index,follow',
    });
  }, [cityLanding]);

  // ?home=<id> deep link — open the matching home's detail modal once homes
  // have loaded. Mirrors the legacy-route handler above (guarded by a ref so
  // it fires exactly once per page load).
  useEffect(() => {
    if (deepLinkHandledRef.current || loading || homes.length === 0) return;
    const params = new URLSearchParams(window.location.search);
    const wantedId = params.get('home');
    if (!wantedId) return;
    const home = homes.find(h => String(h.id) === wantedId);
    if (!home) return;

    deepLinkHandledRef.current = true;
    openDetail(home);
  }, [homes, loading, openDetail]);

  // --- RENDER ---

  const onStorefrontHome = currentPath === '/' || currentPath === '';
  const onInventoryHub = /^\/inventory\/?$/i.test(currentPath);
  const inventoryHubHeading = INVENTORY_H1;
  const uniqueHeading = cityLanding?.heading
    || fallbackListingHeading(currentPath)
    || routeCategory?.heading
    || (onInventoryHub ? inventoryHubHeading : null);

  if (cityLanding && !error) {
    return <CityLanding cityLanding={cityLanding} homes={loading ? [] : homes} />;
  }

  if (loading) {
    return (
      <div className={staticLcp ? 'min-h-screen' : 'min-h-screen bg-[var(--cp-bg)]'}>
        {/* Match the loaded hero's mobile/desktop footprint so the inventory
            response does not push the page down and create a large CLS.
            Unique listing URLs keep their H1 during the fetch so hydration
            never flashes the generic Huffman inventory title. */}
        <section className={`border-b border-[var(--cp-border)] ${staticLcp ? 'relative overflow-hidden' : 'bg-[var(--cp-bg-2)]'}`}>
          {staticLcp ? (
            <div className="pointer-events-none absolute inset-0 -z-10 bg-[linear-gradient(90deg,rgba(5,6,8,0.96),rgba(5,6,8,0.74),rgba(5,6,8,0.9))]" />
          ) : null}
          <div className="mx-auto grid max-w-7xl gap-8 px-4 py-8 sm:px-6 lg:grid-cols-[1.1fr_0.9fr] lg:px-8 lg:py-10">
            <div className="flex min-h-0 flex-col justify-center lg:min-h-[520px]">
              {uniqueHeading ? (
                <h1 className={`mb-4 max-w-3xl text-4xl font-extrabold ${staticLcp ? 'text-white' : 'text-[var(--cp-text)]'}`}>
                  {uniqueHeading}
                </h1>
              ) : (
                <Skeleton className="mb-4" width="45%" height={28} />
              )}
              <Skeleton className="mb-4" width="88%" height={52} />
              {onStorefrontHome ? (
                <>
                  <Skeleton className="mb-2 rounded-md" width="100%" height={44} />
                  <Skeleton className="mb-4 rounded-md" width="100%" height={44} />
                  <Skeleton className="mb-6 rounded-xl" width="100%" height={56} />
                </>
              ) : (
                <Skeleton className="mb-6" width="75%" height={44} />
              )}
              <div className={`mb-6 grid gap-3 ${onStorefrontHome ? 'grid-cols-2' : 'grid-cols-3'}`}>
                {Array.from({ length: onStorefrontHome ? 4 : 3 }).map((_, i) => (
                  <Skeleton key={i} className="rounded-lg" width="100%" height={72} />
                ))}
              </div>
              {!onStorefrontHome && <Skeleton className="rounded-xl" width="100%" height={56} />}
            </div>
            <Skeleton className="min-h-[380px] rounded-xl lg:min-h-0" width="100%" height="100%" />
          </div>
        </section>
        {/* Skeleton cards */}
        <div className={staticLcp ? 'bg-[var(--cp-bg)]' : undefined}>
          <div className="grid gap-6 p-6 max-w-7xl mx-auto"
               style={{ gridTemplateColumns: 'repeat(auto-fill, minmax(300px, 1fr))' }}>
            {Array.from({ length: 6 }).map((_, i) => (
              <SkeletonCard key={i} />
            ))}
          </div>
        </div>
      </div>
    );
  }

  if (error) {
    return (
      <EmptyState
        className="min-h-[60vh]"
        icon={<AlertCircle size={40} />}
        iconWrapClassName="bg-red-50 text-red-400"
        title="Unable to load inventory"
        message={error}
        action={
          <button onClick={fetchInventory} className="btn-primary active:scale-95">
            Try Again
          </button>
        }
        secondary={
          <a href={`tel:${BUSINESS_PHONE_RAW}`} className="text-sm text-blue-600 hover:underline">
            Or call us at {BUSINESS_PHONE}
          </a>
        }
      />
    );
  }

  if (routeCategory && routeHomes.length === 0) {
    return (
      <EmptyState
        className="min-h-[60vh]"
        icon={<Home size={40} />}
        title={`No ${routeCategory.classification} homes are listed right now`}
        message="Browse all homes or contact our team about upcoming and orderable options."
        action={
          <a href="/inventory" className="btn-primary text-sm active:scale-95">
            Browse All Homes
          </a>
        }
        secondary={
          <a href="/contact" className="text-sm text-blue-600 hover:underline">
            Contact Us
          </a>
        }
      />
    );
  }

  // One count per catalog bucket. "On the lot" is available_now only.
  // Pre-owned stays separate. Orderable floorplans are not homes on the lot.
  // There is no combined "houses" total.
  const counts = countCatalog(routeHomes);
  const countLine = formatCatalogCounts(counts, { scope: routeCategory ? 'group' : 'catalog' });
  const heroHome = routeHomes.find(home => getHomeImage(home) && getAvailabilityKind(home) !== 'orderable_floorplan') || routeHomes.find(home => getHomeImage(home)) || routeHomes[0];
  const heroImage = getHomeImage(heroHome);

  return (
    <div className={`min-h-screen text-[var(--cp-text)] ${staticLcp ? '' : 'bg-[var(--cp-bg)]'}`}>
      {/* Hero Section */}
      {/* #050608 matches the hero gradient. White type is measured against this
          opaque base, not the photograph behind it. While the server-painted
          hero is showing, leave the section transparent so that image stays
          the first paint. */}
      <section className={`relative isolate overflow-hidden border-b border-[var(--cp-border)] ${staticLcp ? '' : 'bg-[#050608]'}`}>
        {heroImage && !staticLcp ? (
          <SinglePhoto
            url={heroImage}
            alt=""
            className="absolute inset-0 -z-10 h-full w-full object-cover opacity-35"
            imgProps={{
              'aria-hidden': 'true',
              sizes: getImageSizes('hero-background'),
              loading: 'eager',
              decoding: 'async',
              fetchPriority: 'high',
            }}
          />
        ) : null}
        <div className="absolute inset-0 -z-10 bg-[linear-gradient(90deg,rgba(5,6,8,0.96),rgba(5,6,8,0.74),rgba(5,6,8,0.9))]" />
        <div className="mx-auto grid max-w-7xl gap-8 px-4 py-8 sm:px-6 lg:grid-cols-[1.1fr_0.9fr] lg:px-8 lg:py-10">
          <div className="flex min-h-0 min-w-0 flex-col justify-center lg:min-h-[520px]">
            <div className="mb-4 inline-flex w-fit items-center gap-2 rounded-md border border-white/30 bg-black/45 px-3 py-1.5 font-mono text-xs font-semibold uppercase text-white shadow-sm">
              <span className="cp-blink h-2 w-2 rounded-full bg-white" />
              Confirm availability with our team
            </div>
            <h1 className="max-w-3xl text-3xl font-extrabold leading-tight tracking-normal text-white break-words sm:text-5xl">
              {pathListingHome?.model_name
                || (onHomeListing && !loading && !pathListingHome ? 'This home is no longer listed' : null)
                || cityLanding?.heading
                || fallbackListingHeading(currentPath)
                || routeCategory?.heading
                || (onInventoryHub ? inventoryHubHeading : null)
                || HOME_H1}
            </h1>
            {pathListingHome && (
              <ListingSummary
                home={pathListingHome}
                onGetPrice={() => openLeadForm(pathListingHome, 'price')}
                onApply={() => openLeadForm(pathListingHome, 'apply')}
              />
            )}
            <p className="mt-4 max-w-2xl text-base leading-relaxed text-white/90">
              {pathListingHome
                ? (isUnpricedListing(pathListingHome)
                  ? `${pathListingHome.model_name} at ${BUSINESS_NAME} in ${BUSINESS_CITY}, ${BUSINESS_STATE}. No dollar amount is posted. The total depends on the options, delivery distance, and site setup. Call ${BUSINESS_PHONE}, visit the showroom, or book an appointment.`
                  : `${pathListingHome.model_name} at ${BUSINESS_NAME} in ${BUSINESS_CITY}, ${BUSINESS_STATE}. Confirm current price and availability with our team.`)
                : cityLanding
                  ? cityShopperSentence(cityLanding.city)
                  : onInventoryHub
                    ? `Current manufactured and mobile home inventory at ${BUSINESS_NAME} in ${BUSINESS_CITY}, ${BUSINESS_STATE}. Compare listed homes, pre-owned homes, and orderable floorplans, then call or text to confirm price and availability.`
                    : routeCategory?.description || 'Browse current listed homes plus manufacturer floorplans Texas Home Outlet can custom order. Confirm price and availability with our team before planning a visit.'}
            </p>
            {onStorefrontHome && (
              <>
                <CatalogActions onAskTex={onAskTex} variant="lead" />
                <CatalogSearch searchQuery={searchQuery} setSearchQuery={setSearchQuery} />
              </>
            )}
            <nav className="mt-4 flex flex-wrap gap-2" aria-label="Browse by home type">
              {Object.values(INVENTORY_CATEGORY_ROUTES).map(category => (
                <a
                  key={category.path}
                  href={category.path}
                  aria-current={routeCategory?.path === category.path ? 'page' : undefined}
                  className="inline-flex min-h-11 items-center rounded-md border border-white/35 bg-black/35 px-3 text-sm font-semibold text-white transition hover:border-white/70 hover:bg-black/55 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-white"
                >
                  {category.classification} Homes
                </a>
              ))}
            </nav>
            {!pathListingHome && !onStorefrontHome && <StorefrontLinks currentPath={currentPath} />}

            <div className="mt-6 grid grid-cols-2 gap-3 sm:grid-cols-4" role="group" aria-label="Catalog counts">
              <InventoryMetric icon={Home} label="On the lot" value={counts.availableNow} tone="blue" />
              <InventoryMetric icon={Tag} label="Pre-owned" value={counts.preOwned} />
              <InventoryMetric icon={Box} label="Orderable plans" detail="Not on the lot" value={counts.orderable} />
              <InventoryMetric icon={Box} label="3D tours" value={counts.tours} tone="warn" />
            </div>

            {!onStorefrontHome && (
              <CatalogSearch searchQuery={searchQuery} setSearchQuery={setSearchQuery} />
            )}
            <CatalogActions onAskTex={onAskTex} variant={onStorefrontHome ? 'more' : 'all'} />
            <div className="mt-6 flex flex-wrap items-center gap-3 text-sm font-medium text-white">
              <span className="inline-flex items-center gap-1.5"><MapPin size={14} aria-hidden="true" /> {BUSINESS_FULL_ADDRESS}</span>
              <span className="hidden h-1 w-1 rounded-full bg-white/55 sm:inline-block" />
              <span>{BUSINESS_HOURS}</span>
              <span className="hidden h-1 w-1 rounded-full bg-white/55 sm:inline-block" />
              <span>{countLine}</span>
            </div>
          </div>

          <div className="flex min-w-0 items-center">
            <FeaturedHomeSpotlight
              home={heroHome}
              onClick={() => heroHome && openDetail(heroHome)}
              onGetPrice={() => heroHome && openLeadForm(heroHome, 'price')}
              onApply={() => heroHome && openLeadForm(heroHome, 'apply')}
            />
          </div>
        </div>
      </section>

      {onStorefrontHome && <AreasWeServe />}

      <div className={staticLcp ? 'bg-[var(--cp-bg)]' : undefined}>
      <AdminInventoryPanel enabled={adminAuthed} />

      {onHomeListing && !loading && !pathListingHome && (
        <section className="mx-auto max-w-7xl px-4 py-8 sm:px-6">
          <h2 className="text-2xl font-bold text-[var(--cp-text)]">This home is no longer listed</h2>
          <p className="mt-2 text-[var(--cp-text-secondary)]">
            The manufactured home you requested is sold or has been removed from inventory.
          </p>
          <p className="mt-3">
            <a href="/inventory" className="text-[var(--cp-accent)] underline">Browse current homes for sale</a>
          </p>
        </section>
      )}

      {pathListingHome && (
        <ListingArticle
          home={pathListingHome}
          onGetPrice={() => openLeadForm(pathListingHome, 'price')}
          onApply={() => openLeadForm(pathListingHome, 'apply')}
        />
      )}

      {/* Toolbar */}
      <div className="flex flex-col items-center gap-3 border-b border-[var(--cp-border)] bg-[var(--cp-bg-2)] px-4 pb-4 pt-4">
        <div className="flex items-center gap-3 justify-center flex-wrap">
          <span className="font-mono text-sm text-[var(--cp-muted)]">
            {sortedHomes.length} home{sortedHomes.length !== 1 ? 's' : ''}
          </span>

          {/* Quick status toggles */}
          <div className="flex gap-2 flex-wrap">
            <button
              onClick={() => setFilters(f => ({ ...f, status: '' }))}
              className={`${PILL_BTN} ${filters.status === '' ? 'bg-[var(--cp-accent)] text-[var(--cp-bg)]' : 'bg-[var(--cp-panel)] text-[var(--cp-muted)] hover:text-[var(--cp-text)] hover:border-[var(--cp-border-light)]'}`}
            >All</button>
            <button
              onClick={() => setFilters(f => ({ ...f, status: 'available_now' }))}
              className={`${PILL_BTN} ${filters.status === 'available_now' ? 'bg-[var(--cp-accent)] text-[var(--cp-bg)]' : 'bg-[var(--cp-panel)] text-[var(--cp-muted)] hover:text-[var(--cp-text)] hover:border-[var(--cp-border-light)]'}`}
            >On the Lot ({counts.availableNow})</button>
            <button
              onClick={() => setFilters(f => ({ ...f, status: 'orderable_floorplan' }))}
              className={`${PILL_BTN} ${filters.status === 'orderable_floorplan' ? 'bg-[var(--cp-accent)] text-[var(--cp-bg)]' : 'bg-[var(--cp-panel)] text-[var(--cp-muted)] hover:text-[var(--cp-text)] hover:border-[var(--cp-border-light)]'}`}
            >Orderable ({counts.orderable})</button>
            <button
              onClick={() => setFilters(f => ({ ...f, status: 'pre_owned' }))}
              className={`${PILL_BTN} ${filters.status === 'pre_owned' ? 'bg-[var(--cp-accent)] text-[var(--cp-bg)]' : 'bg-[var(--cp-panel)] text-[var(--cp-muted)] hover:text-[var(--cp-text)] hover:border-[var(--cp-border-light)]'}`}
            >Pre-Owned ({counts.preOwned})</button>
            <button
              type="button"
              aria-pressed={filters.hasTour}
              onClick={() => setFilters(f => ({ ...f, hasTour: !f.hasTour }))}
              className={`inline-flex items-center gap-1.5 ${PILL_BTN} ${filters.hasTour ? 'bg-[var(--cp-accent)] text-[var(--cp-bg)]' : 'bg-[var(--cp-panel)] text-[var(--cp-muted)] hover:text-[var(--cp-text)] hover:border-[var(--cp-border-light)]'}`}
            >
              <Box size={14} /> 3D tour ({counts.tours})
            </button>
            {favorites.size > 0 && (
              <button
                onClick={() => setShowFavoritesOnly(v => !v)}
                aria-pressed={showFavoritesOnly}
                className={`inline-flex items-center gap-1.5 ${PILL_BTN} ${showFavoritesOnly ? 'bg-[var(--cp-accent)] text-[var(--cp-bg)]' : 'bg-[var(--cp-panel)] text-[var(--cp-muted)] hover:text-[var(--cp-text)] hover:border-[var(--cp-border-light)]'}`}
              >
                <Heart size={14} fill="currentColor" /> Saved ({favorites.size})
              </button>
            )}
          </div>
        </div>

        <div className="flex items-center gap-2 justify-center flex-wrap">
          {/* Sort dropdown */}
          <div className="flex items-center gap-1 text-[var(--cp-muted)]">
            <ArrowUpDown size={14} />
            <select
              value={sortBy}
              onChange={(e) => setSortBy(e.target.value)}
              className={CHIP_INPUT}
              aria-label="Sort homes"
            >
              {SORT_OPTIONS.map(opt => (
                <option key={opt.value} value={opt.value}>{opt.label}</option>
              ))}
            </select>
          </div>

          <button
            type="button"
            onClick={() => setShowFilters(!showFilters)}
            className={`inline-flex items-center gap-2 ${PILL_BTN} ${hasActiveFilters || showFilters ? 'bg-[var(--cp-secondary)] text-[var(--cp-bg)]' : 'bg-[var(--cp-panel)] text-[var(--cp-muted)] border-[var(--cp-border)] hover:border-[var(--cp-secondary)] hover:text-[var(--cp-secondary)]'}`}
          >
            <SlidersHorizontal size={16} />
            Filters
            {hasActiveFilters && (
              <span className="bg-white text-blue-600 text-xs font-semibold rounded-full px-2 py-0.5 ml-1">
                {activeFilterCount}
              </span>
            )}
          </button>
          {hasActiveFilters && (
            <button type="button" onClick={clearFilters} className="rounded-md border border-[var(--cp-border)] bg-[var(--cp-panel)] px-4 py-2 text-sm text-[var(--cp-muted)] transition hover:text-[var(--cp-text)]">
              Clear All
            </button>
          )}
        </div>
      </div>

      {/* Expandable Filter Panel */}
      {showFilters && (
        <div className="max-w-7xl mx-auto px-4 pb-4">
          <Card className="!bg-[var(--cp-panel)] !border-[var(--cp-border)] shadow-sm">
            <div className="grid gap-4"
                 style={{ gridTemplateColumns: 'repeat(auto-fill, minmax(200px, 1fr))' }}>
              <div className="flex flex-col gap-1.5">
                <label htmlFor="filter-beds" className="text-xs font-semibold text-[var(--cp-muted)] uppercase tracking-wide flex items-center gap-1">
                  <Bed size={14} aria-hidden="true" /> Bedrooms
                </label>
                <select id="filter-beds" className={CHIP_INPUT} value={filters.beds} onChange={e => setFilters(f => ({ ...f, beds: e.target.value }))}>
                  <option value="">Any</option>
                  <option value="1">1+</option>
                  <option value="2">2+</option>
                  <option value="3">3+</option>
                  <option value="4">4+</option>
                </select>
              </div>
              <div className="flex flex-col gap-1.5">
                <label htmlFor="filter-baths" className="text-xs font-semibold text-[var(--cp-muted)] uppercase tracking-wide flex items-center gap-1">
                  <Bath size={14} aria-hidden="true" /> Bathrooms
                </label>
                <select id="filter-baths" className={CHIP_INPUT} value={filters.baths} onChange={e => setFilters(f => ({ ...f, baths: e.target.value }))}>
                  <option value="">Any</option>
                  <option value="1">1+</option>
                  <option value="2">2+</option>
                  <option value="3">3+</option>
                </select>
              </div>
              <div className="flex flex-col gap-1.5">
                <label htmlFor="filter-home-type" className="text-xs font-semibold text-[var(--cp-muted)] uppercase tracking-wide flex items-center gap-1">
                  <Home size={14} aria-hidden="true" /> Type
                </label>
                <select id="filter-home-type" aria-label="Home type" className={CHIP_INPUT} value={filters.classification} disabled={Boolean(routeCategory)} onChange={e => setFilters(f => ({ ...f, classification: e.target.value }))}>
                  <option value="">Any</option>
                  <option value="Single Wide">Single Wide</option>
                  <option value="Double Wide">Double Wide</option>
                </select>
              </div>
              <div className="flex flex-col gap-1.5">
                <label htmlFor="filter-min-price" className="text-xs font-semibold text-[var(--cp-muted)] uppercase tracking-wide">Min Price</label>
                <input
                  id="filter-min-price"
                  className={CHIP_INPUT}
                  type="number"
                  placeholder="No min"
                  value={filters.minPrice}
                  onChange={e => setFilters(f => ({ ...f, minPrice: e.target.value }))}
                />
              </div>
              <div className="flex flex-col gap-1.5">
                <label htmlFor="filter-max-price" className="text-xs font-semibold text-[var(--cp-muted)] uppercase tracking-wide">Max Price</label>
                <input
                  id="filter-max-price"
                  className={CHIP_INPUT}
                  type="number"
                  placeholder="No max"
                  value={filters.maxPrice}
                  onChange={e => setFilters(f => ({ ...f, maxPrice: e.target.value }))}
                />
              </div>
            </div>
          </Card>
        </div>
      )}

      {/* Home Cards Grid */}
      <div className="mx-auto grid max-w-7xl grid-cols-1 gap-6 px-4 pb-12 pt-6 sm:grid-cols-2 sm:px-6 xl:grid-cols-3">
        {visibleHomes.map((home, idx) => (
          <HomeCard
            key={home.id || idx}
            home={home}
            onClick={() => openDetail(home)}
            onWatchTour={() => openDetail(home, { tour: true })}
            onGetPrice={() => openLeadForm(home, 'price')}
            onApply={() => openLeadForm(home, 'apply')}
            isFavorite={favorites.has(home.id)}
            onToggleFavorite={() => toggleFavorite(home.id)}
          />
        ))}
      </div>

      {hiddenHomeCount > 0 && (
        <div className="mx-auto flex max-w-7xl flex-col items-center gap-3 px-4 pb-12 sm:px-6">
          <p className="font-mono text-xs text-[var(--cp-muted)]" aria-live="polite">
            Showing {visibleHomes.length} of {sortedHomes.length} homes
          </p>
          <button
            type="button"
            onClick={() => {
              setVisibleHomeCount(count => Math.min(count + INVENTORY_PAGE_SIZE, sortedHomes.length));
              trackEvent('inventory_show_more', {
                shown: Math.min(visibleHomes.length + INVENTORY_PAGE_SIZE, sortedHomes.length),
                total: sortedHomes.length,
              });
            }}
            className="inline-flex min-h-12 items-center justify-center rounded-md bg-[var(--cp-accent)] px-8 py-3 text-sm font-bold text-[var(--cp-bg)] transition hover:bg-[var(--cp-accent-hot)]"
          >
            Show {Math.min(INVENTORY_PAGE_SIZE, hiddenHomeCount)} more homes
          </button>
        </div>
      )}

      {sortedHomes.length === 0 && !loading && (
        <EmptyState
          icon={<Search size={36} />}
          title="No homes match your search"
          message="Try adjusting your filters or search terms"
          action={
            <button onClick={clearFilters} className="btn-primary text-sm active:scale-95">
              Clear All Filters
            </button>
          }
        />
      )}

      {/* Detail Modal */}
      {selectedHome && (
        <HomeDetailModal
          home={selectedHome}
          photos={photos}
          activePhotoIndex={activePhotoIndex}
          activeCategory={activeCategory}
          showTour={showTour}
          onClose={closeDetail}
          onPrevPhoto={prevPhoto}
          onNextPhoto={nextPhoto}
          onSetPhotoIndex={(idx) => {
            setActivePhotoIndex(idx);
            trackEvent('photo_clicked', { home: selectedHome.model_name, home_id: getHomeIdentifier(selectedHome), index: idx });
          }}
          onSetCategory={(cat) => setActiveCategory(cat)}
          onToggleTour={() => {
            setShowTour(!showTour);
            if (!showTour) trackEvent('tour_opened', { home: selectedHome.model_name, home_id: getHomeIdentifier(selectedHome) });
          }}
          onAskTex={onAskTex}
          onScheduleTour={() => openLeadForm(selectedHome, 'tour')}
          onGetPrice={() => openLeadForm(selectedHome, 'price')}
          onApply={() => openLeadForm(selectedHome, 'apply')}
          onCreateAd={onCreateAd}
          allHomes={homes}
          onSelectSimilar={setSelectedHome}
        />
      )}

      {/* Lead Capture Modal */}
      {showLeadForm && leadFormHome && (
        <LeadCaptureForm
          home={leadFormHome}
          type={leadFormType}
          onClose={() => { setShowLeadForm(false); setLeadFormHome(null); }}
          onBookAppointment={onBookAppointment}
          onSubmitted={onLeadSubmitted}
        />
      )}
      </div>
    </div>
  );
}


function ListingPhoto({ url, alt, caption, priority = false, onFailed, fit = 'cover' }) {
  const [failed, setFailed] = useState(false);
  if (!url || failed) return null;
  const fitClass = fit === 'contain' ? 'object-contain bg-white' : 'object-cover';
  return (
    <figure className="overflow-hidden rounded-lg border border-[var(--cp-border)] bg-[var(--cp-panel)]">
      <img
        src={url}
        alt={alt}
        className={`h-56 w-full sm:h-64 ${fitClass}`}
        width={960}
        height={640}
        sizes={getImageSizes('listing-page')}
        loading={priority ? 'eager' : 'lazy'}
        fetchPriority={priority ? 'high' : 'low'}
        decoding="async"
        onError={() => {
          setFailed(true);
          onFailed?.();
        }}
      />
      {caption ? (
        <figcaption className="px-3 py-2 text-sm text-[var(--cp-muted)]">{caption}</figcaption>
      ) : null}
    </figure>
  );
}

function PhotosComingSoon({ className = 'flex h-64 items-center justify-center rounded-lg border border-dashed border-[var(--cp-border)] text-sm text-[var(--cp-muted)]' }) {
  return (
    <div className={className}>
      Photos coming soon
    </div>
  );
}

// One curated URL. A 403 unmounts the image so shoppers never sit on a broken
// icon. Featured, detail, hero, and similar surfaces stay on this photo
// instead of walking to the next file.
function SinglePhoto({ url, alt, className, imgProps = {}, fallback = null }) {
  const [failed, setFailed] = useState(false);
  const [seenUrl, setSeenUrl] = useState(url);
  if (url !== seenUrl) {
    setSeenUrl(url);
    setFailed(false);
  }
  if (!url || failed) return fallback;
  return (
    <img
      src={url}
      alt={alt}
      className={className}
      onError={() => setFailed(true)}
      {...imgProps}
      srcSet={generateSrcSet(url)}
    />
  );
}

// ─── Home Card Component ───
export function ListingArticle({ home, onGetPrice, onApply }) {
  const specs = home?.specs || {};
  const maker = publicManufacturerLine(home?.manufacturer, BUSINESS_NAME);
  const pagePhotos = listingPagePhotos(home);
  const planPhotos = listingFloorplanImages(home);
  const planSet = new Set(planPhotos);
  const realPhotos = pagePhotos.filter((url) => url && !planSet.has(url));
  const galleryKey = `${realPhotos.join('\n')}\n--\n${planPhotos.join('\n')}`;
  const [galleryState, setGalleryState] = useState({ galleryKey, failedReal: 0, failedPlan: 0 });
  const [watchTour, setWatchTour] = useState(false);
  if (galleryState.galleryKey !== galleryKey) {
    setGalleryState({ galleryKey, failedReal: 0, failedPlan: 0 });
  }
  const failedReal = galleryState.galleryKey === galleryKey ? galleryState.failedReal : 0;
  const failedPlan = galleryState.galleryKey === galleryKey ? galleryState.failedPlan : 0;
  const usePlans = realPhotos.length === 0 || failedReal >= realPhotos.length;
  const photos = usePlans ? planPhotos : realPhotos;
  const failedCount = usePlans ? failedPlan : failedReal;
  const onlyFloorplan = usePlans && photos.length > 0;
  const allPhotosFailed = photos.length === 0 || failedCount >= photos.length;
  const tourUrl = matterportTourUrl(home);
  return (
    <article className="mx-auto max-w-7xl px-4 py-8 sm:px-6">
      <div className="grid gap-6 lg:grid-cols-[1.1fr_0.9fr]">
        <div className="order-2 min-w-0 lg:order-1">
          {photos.length > 0 && !allPhotosFailed ? (
            <div className="grid gap-3 sm:grid-cols-2">
              {photos.map((url, index) => (
                <ListingPhoto
                  key={url}
                  url={url}
                  alt={listingImageAlt(home, url, index + 1, photos.length, { floorplan: onlyFloorplan })}
                  caption={onlyFloorplan ? 'Floor plan' : ''}
                  fit={onlyFloorplan ? 'contain' : 'cover'}
                  priority={index === 0 && !hasStaticLcpImage()}
                  onFailed={() => setGalleryState((state) => {
                    if (state.galleryKey !== galleryKey) {
                      return usePlans
                        ? { galleryKey, failedReal: 0, failedPlan: 1 }
                        : { galleryKey, failedReal: 1, failedPlan: 0 };
                    }
                    return usePlans
                      ? { galleryKey, failedReal: state.failedReal, failedPlan: state.failedPlan + 1 }
                      : { galleryKey, failedReal: state.failedReal + 1, failedPlan: state.failedPlan };
                  })}
                />
              ))}
            </div>
          ) : (
            <PhotosComingSoon />
          )}
        </div>
        <div className="order-1 min-w-0 lg:order-2">
          {maker ? (
            <p className="text-sm text-[var(--cp-muted)]">{maker}</p>
          ) : null}
          <p className="mt-3 hidden text-3xl font-bold text-[var(--cp-accent)] lg:block">
            <PublicPrice home={home} className="hidden lg:block" />
          </p>
          <ul className="mt-4 space-y-1 text-[var(--cp-text-secondary)]">
            {specs.beds ? <li>Beds: {specs.beds}</li> : null}
            {specs.baths ? <li>Baths: {specs.baths}</li> : null}
            {specs.sq_ft ? <li>Square feet: {Number(specs.sq_ft).toLocaleString()}</li> : null}
            {specs.dimensions ? <li>Dimensions: {specs.dimensions}</li> : null}
            {home.stock_number || home.id ? <li>Stock #{home.stock_number || home.id}</li> : null}
          </ul>
          <div className="mt-6">
            {tourUrl && (
              <div className="mb-3">
                <a
                  href={tourUrl}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="mb-2 inline-flex min-h-11 w-full items-center justify-center gap-1.5 rounded-md border border-[var(--cp-secondary)] bg-white py-2.5 text-sm font-semibold text-[var(--cp-secondary)] no-underline"
                >
                  <Box size={16} aria-hidden="true" /> Open 3D tour
                </a>
                <button
                  type="button"
                  aria-pressed={watchTour}
                  onClick={() => setWatchTour((open) => !open)}
                  className="inline-flex min-h-11 w-full items-center justify-center gap-1.5 rounded-md border border-[var(--cp-border)] bg-[var(--cp-bg-2)] py-2.5 text-sm font-semibold text-[var(--cp-text-secondary)]"
                >
                  <Box size={16} aria-hidden="true" /> {watchTour ? 'Hide 3D tour' : 'Watch 3D tour'}
                </button>
                {watchTour && (
                  <iframe
                    src={tourUrl}
                    title={`${home.model_name} 3D Tour`}
                    className="mt-3 h-72 w-full rounded-lg border border-[var(--cp-border)]"
                    allowFullScreen
                  />
                )}
              </div>
            )}
            <div className="hidden lg:block">
              <ListingActions home={home} onApply={onApply} onGetPrice={onGetPrice} />
            </div>
            <a href="/inventory" className="mt-3 inline-flex min-h-11 items-center rounded-md border border-[var(--cp-border)] px-5 py-3 text-sm font-semibold">
              Browse all homes
            </a>
            <StorefrontLinks currentPath={listingPath(home) || '/homes'} tone="dark" />
          </div>
        </div>
      </div>
    </article>
  );
}


export function HomeCard({ home, onClick, onGetPrice, onApply, isFavorite = false, onToggleFavorite, onWatchTour }) {
  // Real photos stay the hero. When a listing has none — or every photo URL
  // fails — the floor-plan drawing is the card image so the tile is never blank.
  const floorplanUrls = getFloorplanUrls(home);
  const floorplanImages = listingFloorplanImages(home);
  const galleryPhotos = getListingPhotos(home, { ranked: true });
  const photoCount = galleryPhotos.length;
  const galleryKey = JSON.stringify([home.id, galleryPhotos, floorplanImages]);
  const initialAttempt = {
    galleryKey,
    index: 0,
    planIndex: 0,
    usePlan: galleryPhotos.length === 0 && floorplanImages.length > 0,
  };
  const [heroAttempt, setHeroAttempt] = useState(initialAttempt);
  // Failures belong to this ordered gallery, not to a later home or refresh.
  // Reset before rendering children so a refreshed gallery starts at its hero.
  if (heroAttempt.galleryKey !== galleryKey) {
    setHeroAttempt(initialAttempt);
  }
  const attempt = heroAttempt.galleryKey === galleryKey ? heroAttempt : initialAttempt;
  const heroIndex = attempt.index;
  const planIndex = attempt.planIndex;
  const usePlan = attempt.usePlan;
  const heroImage = usePlan ? (floorplanImages[planIndex] || '') : (galleryPhotos[heroIndex] || '');
  // 'loading' → 'loaded' | 'slow' | 'failed'.
  //
  // 'slow' and 'failed' are deliberately DIFFERENT states. 'failed' means the
  // browser reported a real error (onError) and the photo is never coming, so
  // we swap in a placeholder. 'slow' only means the watchdog lost patience —
  // the <img> stays mounted so a photo that is merely late can still arrive
  // and heal the card. Collapsing these two is what caused staff to see
  // "Photos Coming Soon" on homes that had 21 photos (see watchdog note below).
  const [heroLoadState, setHeroLoadState] = useState(heroImage ? 'loading' : 'empty');
  const heroRef = useRef(null);
  const hasFloorplanOnly = !heroImage && (
    home.media_quality?.status === 'floorplan_only' || floorplanUrls.length > 0
  );
  // Build-to-order homes carry no stock photography by design (verified: every
  // photo-less home in the catalog is is_orderable; zero listed homes
  // lack photos). Treat a missing photo on these as intentional and brand it,
  // rather than rendering a generic "coming soon" empty state.
  const cardHref = listingHref(home);
  const isOrderOnly = (
    home.is_orderable === true || getAvailabilityKind(home) === 'orderable_floorplan'
  );
  const showOrderOnlyPlaceholder = isOrderOnly && (
    !heroImage || heroLoadState === 'failed'
  );
  const tourUrl = matterportTourUrl(home);
  const hasTour = !!tourUrl;
  const specs = home.specs || {};
  const maker = publicManufacturer(home.manufacturer);
  const categories = home.image_categories || {};

  // Hero watchdog.
  //
  // The <img> below is loading="lazy", so the browser does not even REQUEST it
  // until the card nears the viewport. A watchdog armed at mount therefore
  // raced a download that had not started, and every below-the-fold card was
  // declared broken ~4.5s after page load. Arm the timer only once the card is
  // actually near the viewport, so we measure real load time rather than
  // scroll distance.
  useEffect(() => {
    setHeroLoadState(heroImage ? 'loading' : 'empty');
    if (!heroImage) return undefined;

    let timeout;
    const armWatchdog = () => {
      timeout = window.setTimeout(() => {
        // Never overwrite a settled state; 'slow' keeps the <img> mounted.
        setHeroLoadState((state) => (state === 'loading' ? 'slow' : state));
      }, 4500);
    };

    const node = heroRef.current;
    if (!node || typeof IntersectionObserver === 'undefined') {
      // No observer support (or jsdom): fall back to arming immediately.
      armWatchdog();
      return () => window.clearTimeout(timeout);
    }

    const observer = new IntersectionObserver((entries) => {
      if (entries.some((entry) => entry.isIntersecting)) {
        observer.disconnect();
        armWatchdog();
      }
    }, { rootMargin: '200px' });
    observer.observe(node);

    return () => {
      observer.disconnect();
      window.clearTimeout(timeout);
    };
  }, [heroImage, galleryKey]);

  return (
    <Card padded={false} hover className="group !bg-[var(--cp-panel)] !border-[var(--cp-border)]">
      {/* Image — click opens detail */}
      <div
        ref={heroRef}
        className="relative h-[220px] overflow-hidden bg-[var(--cp-bg-2)] cursor-pointer"
      >
        {cardHref ? (
          <a
            href={cardHref}
            className="absolute inset-0 z-[1]"
            aria-label={`View ${home.model_name}`}
          />
        ) : (
          <button type="button" className="absolute inset-0 z-[1]" aria-label={`View ${home.model_name}`} onClick={onClick} />
        )}
        {heroImage && heroLoadState !== 'failed' ? (
          <>
          <img
            src={heroImage}
            srcSet={generateSrcSet(heroImage)}
            sizes={getImageSizes('card-grid')}
            alt={listingImageAlt(
              home,
              heroImage,
              usePlan ? 1 : heroIndex + 1,
              usePlan ? 1 : Math.max(photoCount, 1),
              { floorplan: usePlan },
            )}
            className={usePlan
              ? 'w-full h-full object-contain bg-white'
              : 'w-full h-full object-cover transition-transform duration-300 group-hover:scale-105'}
            loading="lazy"
            decoding="async"
            onLoad={() => setHeroLoadState('loaded')}
            onError={() => {
              if (!usePlan && heroIndex + 1 < galleryPhotos.length) {
                setHeroAttempt({ galleryKey, index: heroIndex + 1, planIndex: 0, usePlan: false });
                return;
              }
              if (!usePlan && floorplanImages.length > 0) {
                setHeroAttempt({ galleryKey, index: heroIndex, planIndex: 0, usePlan: true });
                setHeroLoadState('loading');
                return;
              }
              if (usePlan && planIndex + 1 < floorplanImages.length) {
                setHeroAttempt({ galleryKey, index: heroIndex, planIndex: planIndex + 1, usePlan: true });
                setHeroLoadState('loading');
                return;
              }
              setHeroLoadState('failed');
            }}
          />
          {usePlan && (
            <span className="pointer-events-none absolute bottom-3 left-3 z-[2] rounded-md bg-white/95 px-2 py-1 text-xs font-semibold text-slate-700 shadow">
              Floor plan
            </span>
          )}
          {/* Slow, not broken: a quiet shimmer over the still-loading <img>.
              It clears itself the moment onLoad fires. */}
          {heroLoadState === 'slow' && (
            <div
              aria-hidden="true"
              className="absolute inset-0 animate-pulse bg-[var(--cp-bg-2)] flex items-center justify-center"
            >
              <Camera size={28} className="text-[var(--cp-muted)]" />
            </div>
          )}
          </>
        ) : showOrderOnlyPlaceholder ? (
          /* Branded build-to-order placeholder (NOT a broken <img>).
             role="img" + aria-label keeps it accessible to screen readers. */
          <div
            role="img"
            aria-label={`${home.model_name} — Build-to-Order model. Photos available on request; this home is built to order.`}
            className="tho-order-only-placeholder w-full h-full flex flex-col items-center justify-center gap-2 text-center px-4 bg-gradient-to-br from-[var(--cp-accent-dim)] to-[var(--cp-bg-2)]"
          >
            <Home size={32} className="text-[var(--cp-accent)]" aria-hidden="true" />
            <span className="text-sm font-semibold text-[var(--cp-text-secondary)]">Build-to-Order</span>
            <span className="text-xs text-[var(--cp-muted)] max-w-[16rem]">
              Photos available on request — this model is built to order
            </span>
          </div>
        ) : (
          <div className="w-full h-full flex flex-col items-center justify-center gap-2 bg-[var(--cp-bg-2)] border-2 border-dashed border-[var(--cp-border-light)] m-0">
            <Camera size={32} className="text-[var(--cp-muted)]" />
            <span className="text-sm font-semibold text-[var(--cp-text-secondary)]">Photos Coming Soon</span>
            {hasFloorplanOnly && (
              <span className="text-xs font-semibold text-[var(--cp-accent)] px-2 py-1 bg-[var(--cp-accent-dim)] rounded-md">
                Floorplan Available
              </span>
            )}
            {heroImage && heroLoadState === 'failed' && (
              <span className="text-xs font-semibold text-[var(--cp-muted)]">
                Photo Unavailable
              </span>
            )}
          </div>
        )}

        {/* Status badge — top-left. Build-to-order homes get an explicit
            "Order-Only Model" pill so the missing photo reads as intentional. */}
        <div className="absolute top-3 left-3 flex flex-col gap-2">
          <StatusBadge status={home.status} kind="home" size="md" />
          {showOrderOnlyPlaceholder && (
            <span className="tho-order-only-badge inline-flex items-center self-start px-2.5 py-1 rounded-full text-xs font-semibold bg-[var(--cp-accent)] text-[var(--cp-bg)] shadow">
              <span aria-hidden="true">Order-Only Model</span>
              <span className="sr-only">Order-only model — built to order</span>
            </span>
          )}
        </div>

        {/* Favorite toggle — top-right (does not open the detail modal) */}
        {onToggleFavorite && (
          <button
            type="button"
            aria-label={isFavorite ? 'Saved' : 'Save home'}
            aria-pressed={isFavorite}
            onClick={(e) => { e.stopPropagation(); onToggleFavorite(); }}
            className={`absolute top-3 right-3 z-[2] inline-flex h-9 w-9 items-center justify-center rounded-full bg-black/55 backdrop-blur-sm transition hover:bg-black/70 ${isFavorite ? 'text-[var(--cp-accent)]' : 'text-white'}`}
          >
            <Heart size={18} fill={isFavorite ? 'currentColor' : 'none'} />
          </button>
        )}

        {/* Bottom-right badges. The tour chip sits above the card link so
            the label opens the Matterport tour instead of the listing page. */}
        <div className="absolute bottom-3 right-3 z-[2] flex gap-2">
          {photoCount > 1 && (
            <span className="inline-flex items-center gap-1 px-3 py-1 rounded-full text-xs text-white bg-black/60">
              <Camera size={12} /> {photoCount}
            </span>
          )}
          {hasTour && (
            <a
              href={tourUrl}
              target="_blank"
              rel="noopener noreferrer"
              aria-label={`Open 3D tour for ${home.model_name}`}
              onClick={(event) => event.stopPropagation()}
              className="inline-flex items-center gap-1 px-3 py-1 rounded-full text-xs text-white bg-black/70 font-semibold no-underline"
            >
              <Box size={12} aria-hidden="true" /> 3D Tour
            </a>
          )}
        </div>
      </div>

      {/* Info */}
      <div className="p-5">
        <h3 className="text-lg font-bold text-[var(--cp-text)] leading-tight">
          {cardHref ? (
            <a href={cardHref} className="hover:underline">{home.model_name}</a>
          ) : (
            <button type="button" className="text-left" onClick={onClick}>{home.model_name}</button>
          )}
        </h3>
        {maker ? (
          <p className="text-sm text-[var(--cp-text-secondary)] mt-1">{maker}</p>
        ) : null}

        <div className="flex gap-4 my-4 py-3 border-t border-b border-[var(--cp-border)] text-sm text-[var(--cp-text-secondary)]">
          {specs.beds && (
            <span className="inline-flex items-center gap-1.5"><Bed size={14} /> {specs.beds} Bed</span>
          )}
          {specs.baths && (
            <span className="inline-flex items-center gap-1.5"><Bath size={14} /> {specs.baths} Bath</span>
          )}
          {specs.sq_ft && (
            <span className="inline-flex items-center gap-1.5"><Maximize2 size={14} /> {specs.sq_ft.toLocaleString()} sqft</span>
          )}
        </div>

        {/* Room category badges */}
        {Object.keys(categories).length > 0 && (
          <div className="flex flex-wrap gap-1.5 mb-3">
            {categories.kitchen && (
              <span className="inline-block text-[0.7rem] font-semibold px-2 py-0.5 rounded-full uppercase tracking-wide bg-amber-100 text-amber-800">
                Kitchen
              </span>
            )}
            {categories.bedroom && (
              <span className="inline-block text-[0.7rem] font-semibold px-2 py-0.5 rounded-full uppercase tracking-wide bg-blue-100 text-blue-800">
                Bedroom
              </span>
            )}
            {categories.bathroom && (
              <span className="inline-block text-[0.7rem] font-semibold px-2 py-0.5 rounded-full uppercase tracking-wide bg-emerald-100 text-emerald-800">
                Bathroom
              </span>
            )}
          </div>
        )}

        <div className="text-xl font-bold text-[var(--cp-accent)] mb-3">
          {isUnpricedListing(home)
            ? <PublicPrice home={home} className="text-[var(--cp-muted)] text-base font-medium" />
            : displayPrice(home)
          }
          {!isUnpricedListing(home) && pricePerSqft(home.price_value, specs.sq_ft) && (
            <span className="block text-xs font-medium text-[var(--cp-muted)]">
              {pricePerSqft(home.price_value, specs.sq_ft)}
            </span>
          )}
        </div>

        <div className="space-y-2">
          {tourUrl && (
            onWatchTour ? (
              <button
                type="button"
                onClick={(event) => {
                  event.preventDefault();
                  event.stopPropagation();
                  onWatchTour();
                }}
                className="inline-flex min-h-11 w-full items-center justify-center gap-1.5 rounded-md border border-[var(--cp-secondary)] bg-white py-2.5 text-sm font-semibold text-[var(--cp-secondary)]"
              >
                <Box size={16} aria-hidden="true" /> Watch 3D tour
              </button>
            ) : (
              <a
                href={tourUrl}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex min-h-11 w-full items-center justify-center gap-1.5 rounded-md border border-[var(--cp-secondary)] bg-white py-2.5 text-sm font-semibold text-[var(--cp-secondary)] no-underline"
              >
                <Box size={16} aria-hidden="true" /> Watch 3D tour
              </a>
            )
          )}
          {cardHref ? (
            <a
              href={cardHref}
              className="inline-flex min-h-11 w-full items-center justify-center gap-1.5 rounded-md border border-[var(--cp-border)] bg-[var(--cp-bg-2)] py-2.5 text-sm font-medium text-[var(--cp-text-secondary)] no-underline transition hover:border-[var(--cp-secondary)] hover:text-[var(--cp-secondary)]"
            >
              <Eye size={16} /> View Details
            </a>
          ) : (
            <button
              className="inline-flex min-h-11 w-full items-center justify-center gap-1.5 rounded-md border border-[var(--cp-border)] bg-[var(--cp-bg-2)] py-2.5 text-sm font-medium text-[var(--cp-text-secondary)] transition hover:border-[var(--cp-secondary)] hover:text-[var(--cp-secondary)]"
              onClick={onClick}
            >
              <Eye size={16} /> View Details
            </button>
          )}
          <ListingActions home={home} onApply={onApply} onGetPrice={onGetPrice} />
        </div>
      </div>
    </Card>
  );
}


// ─── Home Detail Modal ───
function HomeDetailModal({
  home, photos, activePhotoIndex, activeCategory, showTour,
  onClose, onPrevPhoto, onNextPhoto, onSetPhotoIndex, onSetCategory,
  onToggleTour, onAskTex, onScheduleTour, onGetPrice, onApply, onCreateAd,
  allHomes, onSelectSimilar
}) {
  const specs = home.specs || {};
  const maker = publicManufacturer(home.manufacturer);
  const categories = home.image_categories || {};
  const categoryKeys = Object.keys(categories);
  const tourUrl = matterportTourUrl(home);
  const hasTour = !!tourUrl;
  // After PR #43 the canonical field is `floorplan_url`. Fall back to the
  // legacy `floor_plan_url` spelling for older Firestore docs.
  const floorplan = rewriteMediaUrl(home.floorplan_url || home.floor_plan_url || '');
  const isCallForPrice = isUnpricedListing(home);
  const isOrderableFloorplan = getAvailabilityKind(home) === 'orderable_floorplan';

  const modalRef = useRef(null);
  useFocusTrap(modalRef);

  // Share / deep-link. Uses the native share sheet when available, otherwise
  // copies the link and shows a transient confirmation (no toast context here).
  const [shareCopied, setShareCopied] = useState(false);
  const handleShare = useCallback(async () => {
    const url = listingShareUrl(home);
    try {
      if (typeof navigator !== 'undefined' && navigator.share) {
        await navigator.share({ title: home.model_name, url });
        return;
      }
      if (typeof navigator !== 'undefined' && navigator.clipboard) {
        await navigator.clipboard.writeText(url);
        setShareCopied(true);
        window.setTimeout(() => setShareCopied(false), 2000);
      }
    } catch {
      // User dismissed the share sheet or clipboard was blocked — no-op.
    }
  }, [home]);

  // Floorplan view is a peer of the Photos / 3D Tour view inside the
  // gallery area. State is local to the modal because the parent already
  // owns Photos<->Tour switching via showTour, and floorplan is purely a
  // detail-modal concern.
  const [showFloorplan, setShowFloorplan] = useState(() => photos.length === 0 && !!floorplan);
  useEffect(() => {
    setShowFloorplan(photos.length === 0 && !!floorplan);
  }, [floorplan, home.id, home.model_name, photos.length]);
  // If the user toggles into 3D Tour, reset the floorplan view so the
  // gallery area only renders one thing at a time.
  useEffect(() => {
    if (showTour && showFloorplan) setShowFloorplan(false);
  }, [showTour, showFloorplan]);

  // Touch swipe for mobile
  const touchStart = useRef(null);
  const handleTouchStart = (e) => { touchStart.current = e.touches[0].clientX; };
  const handleTouchEnd = (e) => {
    if (touchStart.current === null) return;
    const diff = touchStart.current - e.changedTouches[0].clientX;
    if (Math.abs(diff) > 50) {
      if (diff > 0) onNextPhoto();
      else onPrevPhoto();
    }
    touchStart.current = null;
  };

  return (
    <div
      className="fixed inset-0 z-[100] flex items-end justify-center bg-black/75 sm:items-center sm:p-4"
      onClick={onClose}
    >
      <div
        ref={modalRef}
        className="relative flex h-[100dvh] w-full max-w-4xl flex-col overflow-hidden bg-white sm:h-auto sm:max-h-[90vh] sm:rounded-2xl"
        onClick={e => e.stopPropagation()}
      >
        {/* Header actions — share + close */}
        <div className="absolute top-4 right-4 z-10 flex items-center gap-2">
          {shareCopied && (
            <span className="rounded-full bg-black/70 px-3 py-1.5 text-xs font-medium text-white">
              Link copied!
            </span>
          )}
          <button
            onClick={handleShare}
            aria-label="Share home"
            className="w-10 h-10 rounded-full bg-black/50 hover:bg-black/70 text-white flex items-center justify-center transition"
          >
            <Share2 size={20} />
          </button>
          <button
            onClick={onClose}
            aria-label="Close"
            className="w-10 h-10 rounded-full bg-black/50 hover:bg-black/70 text-white flex items-center justify-center transition"
          >
            <X size={24} />
          </button>
        </div>

        {/* Photo Gallery Section */}
        <div className="bg-slate-800 relative">
          {showTour && hasTour ? (
            <>
              <div className="tho-listing-gallery">
                <iframe
                  src={tourUrl}
                  title={`${home.model_name} 3D Tour`}
                  className="w-full h-full border-0"
                  allowFullScreen
                />
              </div>
              <a
                href={tourUrl}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex w-full items-center justify-center gap-1.5 bg-slate-900 px-3 py-2 text-sm font-semibold text-white no-underline"
              >
                Open 3D tour
              </a>
            </>
          ) : showFloorplan ? (
            <div className="tho-listing-gallery relative flex items-center justify-center overflow-hidden bg-slate-50">
              {floorplan ? (
                <>
                  <SinglePhoto
                    url={floorplan}
                    alt={listingImageAlt(home, floorplan, 1, 1, { floorplan: true })}
                    className="max-w-full max-h-full object-contain bg-white"
                    imgProps={{
                      sizes: getImageSizes('modal'),
                      loading: 'lazy',
                      decoding: 'async',
                    }}
                    fallback={(
                      <div className="flex flex-col items-center justify-center gap-3 text-slate-400">
                        <Grid3X3 size={48} className="text-slate-200" />
                        <p>Floorplan unavailable</p>
                      </div>
                    )}
                  />
                  <a
                    href={floorplan}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="absolute bottom-4 right-4 px-3.5 py-2 bg-slate-900/85 hover:bg-slate-900 text-white rounded-full text-[13px] font-medium transition-colors"
                  >
                    View larger
                  </a>
                </>
              ) : (
                <div className="flex flex-col items-center justify-center gap-3 text-slate-400">
                  <Grid3X3 size={48} className="text-slate-200" />
                  <p>Floorplan unavailable</p>
                </div>
              )}
            </div>
          ) : photos.length > 0 ? (
            <div
              className="tho-listing-gallery relative flex items-center justify-center"
              onTouchStart={handleTouchStart}
              onTouchEnd={handleTouchEnd}
            >
              <SinglePhoto
                url={photos[activePhotoIndex]}
                alt={listingImageAlt(home, photos[activePhotoIndex], activePhotoIndex + 1, photos.length)}
                className="max-h-full max-w-full object-contain"
                imgProps={{
                  width: 1200,
                  height: 800,
                  sizes: getImageSizes('modal'),
                  loading: 'eager',
                  fetchPriority: 'high',
                  decoding: 'async',
                }}
                fallback={floorplan ? (
                  <div className="flex h-full w-full flex-col items-center justify-center bg-white">
                    <SinglePhoto
                      url={floorplan}
                      alt={listingImageAlt(home, floorplan, 1, 1, { floorplan: true })}
                      className="max-h-full max-w-full object-contain bg-white"
                      imgProps={{
                        sizes: getImageSizes('modal'),
                        loading: 'eager',
                        decoding: 'async',
                      }}
                      fallback={(
                        <div className="flex flex-col items-center justify-center gap-3 text-slate-300">
                          <Camera size={48} className="text-slate-500" />
                          <p>Photo unavailable</p>
                        </div>
                      )}
                    />
                    <span className="mt-2 text-sm font-semibold text-slate-600">Floor plan</span>
                  </div>
                ) : (
                  <div className="flex flex-col items-center justify-center gap-3 text-slate-300">
                    <Camera size={48} className="text-slate-500" />
                    <p>Photo unavailable</p>
                  </div>
                )}
              />
              {photos.length > 1 && (
                <>
                  <button
                    onClick={onPrevPhoto}
                    aria-label="Previous photo"
                    className="absolute left-4 top-1/2 -translate-y-1/2 w-11 h-11 rounded-full bg-black/50 hover:bg-black/70 text-white flex items-center justify-center transition"
                  >
                    <ChevronLeft size={24} />
                  </button>
                  <button
                    onClick={onNextPhoto}
                    aria-label="Next photo"
                    className="absolute right-4 top-1/2 -translate-y-1/2 w-11 h-11 rounded-full bg-black/50 hover:bg-black/70 text-white flex items-center justify-center transition"
                  >
                    <ChevronRight size={24} />
                  </button>
                  <span className="absolute bottom-4 right-4 px-3 py-1 rounded-full text-sm text-white bg-black/60">
                    {activePhotoIndex + 1} / {photos.length}
                  </span>
                </>
              )}
            </div>
          ) : (
            <div className="tho-listing-gallery flex flex-col items-center justify-center gap-4 text-gray-400">
              <Home size={48} className="text-gray-300" />
              <p>No photos available</p>
            </div>
          )}

          {/* Category Tabs + Thumbnail Strip */}
          <div className="bg-slate-900 px-3 py-3">
            <div className="flex gap-2 mb-3 flex-wrap">
              <button
                className={`inline-flex items-center gap-2 px-4 py-2 rounded-lg text-sm font-medium transition border-0 ${!showTour && !showFloorplan ? 'bg-blue-600 text-white' : 'bg-white/10 text-white/80 hover:bg-white/20 hover:text-white'}`}
                onClick={() => { if (showTour) onToggleTour(); setShowFloorplan(false); }}
              >
                <Camera size={14} /> Photos ({photos.length})
              </button>
              {hasTour && (
                <button
                  className={`inline-flex items-center gap-2 px-4 py-2 rounded-lg text-sm font-medium transition border-0 ${showTour ? 'bg-blue-600 text-white' : 'bg-white/10 text-white/80 hover:bg-white/20 hover:text-white'}`}
                  onClick={() => { setShowFloorplan(false); if (!showTour) onToggleTour(); }}
                >
                  <Box size={14} /> 3D Tour
                </button>
              )}
              {floorplan && (
                <button
                  type="button"
                  className={`inline-flex items-center gap-2 px-4 py-2 rounded-lg text-sm font-medium transition border-0 ${showFloorplan ? 'bg-blue-600 text-white' : 'bg-white/10 text-white/80 hover:bg-white/20 hover:text-white'}`}
                  onClick={() => { if (showTour) onToggleTour(); setShowFloorplan(true); }}
                >
                  <Grid3X3 size={14} /> Floor Plan
                </button>
              )}
            </div>

            {categoryKeys.length > 0 && !showTour && !showFloorplan && (
              <div className="flex gap-2 mb-3 flex-wrap">
                <button
                  className={`px-3 py-1.5 rounded-md text-xs font-medium transition ${activeCategory === 'all' ? 'bg-blue-600 text-white' : 'bg-white/10 text-white/80 hover:bg-white/20 hover:text-white'}`}
                  onClick={() => onSetCategory('all')}
                >All</button>
                {categoryKeys.map(cat => (
                  <button
                    key={cat}
                    className={`px-3 py-1.5 rounded-md text-xs font-medium transition ${activeCategory === cat ? 'bg-blue-600 text-white' : 'bg-white/10 text-white/80 hover:bg-white/20 hover:text-white'}`}
                    onClick={() => onSetCategory(cat)}
                  >
                    {cat.charAt(0).toUpperCase() + cat.slice(1)} ({categories[cat].length})
                  </button>
                ))}
              </div>
            )}

            {!showTour && !showFloorplan && photos.length > 1 && (
              <div className="flex gap-2 overflow-x-auto pb-1">
                {photos.map((photo, idx) => (
                  <button
                    key={idx}
                    className={`flex-shrink-0 w-20 h-[60px] rounded-md overflow-hidden border-2 transition ${idx === activePhotoIndex ? 'border-blue-500 opacity-100' : 'border-transparent opacity-70 hover:opacity-100 hover:border-blue-500'}`}
                    onClick={() => onSetPhotoIndex(idx)}
                  >
                    <SinglePhoto
                      url={photo}
                      alt={listingImageAlt(home, photo, idx + 1, photos.length)}
                      className="w-full h-full object-cover"
                      imgProps={{
                        sizes: getImageSizes('modal-thumbnail'),
                        loading: 'lazy',
                        decoding: 'async',
                      }}
                    />
                  </button>
                ))}
              </div>
            )}
          </div>
        </div>

        {/* Info Section */}
        <div className="p-6 overflow-y-auto flex-1">
          <div className="flex items-start justify-between gap-4 mb-5">
            <div>
              <h2 className="text-2xl font-bold text-slate-800">{home.model_name}</h2>
              {maker ? (
                <p className="text-sm text-gray-700 mt-0.5">{maker}</p>
              ) : null}
            </div>
            <StatusBadge status={home.status} kind="home" size="md" />
          </div>

          {/* Specs Row */}
          <div className="flex gap-6 mb-5 flex-wrap">
            {specs.beds && (
              <div className="flex items-center gap-2 text-slate-600">
                <Bed size={20} />
                <span className="font-bold text-slate-800">{specs.beds}</span>
                <span className="text-sm">Beds</span>
              </div>
            )}
            {specs.baths && (
              <div className="flex items-center gap-2 text-slate-600">
                <Bath size={20} />
                <span className="font-bold text-slate-800">{specs.baths}</span>
                <span className="text-sm">Baths</span>
              </div>
            )}
            {specs.sq_ft && (
              <div className="flex items-center gap-2 text-slate-600">
                <Maximize2 size={20} />
                <span className="font-bold text-slate-800">{specs.sq_ft.toLocaleString()}</span>
                <span className="text-sm">Sq Ft</span>
              </div>
            )}
            {specs.dimensions && (
              <div className="flex items-center gap-2 text-slate-600">
                <Grid3X3 size={20} />
                <span className="font-bold text-slate-800">{specs.dimensions}</span>
                <span className="text-sm">Dimensions</span>
              </div>
            )}
          </div>

          {/* Price */}
          <div className="flex items-center gap-4 mb-5 flex-wrap">
            <div className="flex flex-col">
              <span className="text-3xl font-bold text-green-900">
                {isCallForPrice ? <PublicPrice home={home} /> : displayPrice(home)}
              </span>
              {!isCallForPrice && pricePerSqft(home.price_value, specs.sq_ft) && (
                <span className="text-sm font-medium text-gray-500">
                  {pricePerSqft(home.price_value, specs.sq_ft)}
                </span>
              )}
            </div>
            {isCallForPrice && (
              <button
                type="button"
                className="inline-flex items-center gap-2 px-4 py-2.5 rounded-lg font-medium text-white bg-[var(--cp-secondary)] hover:bg-[var(--tho-primary-dark)] transition"
                onClick={onGetPrice}
              >
                <DollarSign size={16} /> Check Price
              </button>
            )}
          </div>

          {/* Features */}
          {home.features && home.features.length > 0 && (
            <div className="mb-5">
              <h3 className="text-base font-semibold text-slate-800 mb-3">Features</h3>
              <ul className="grid gap-2 list-none"
                  style={{ gridTemplateColumns: 'repeat(auto-fill, minmax(200px, 1fr))' }}>
                {home.features.map((f, i) => (
                  <li key={i} className="flex items-center gap-2 text-sm text-slate-600">
                    <span className="w-1.5 h-1.5 rounded-full bg-blue-500 flex-shrink-0" aria-hidden="true" />
                    {f}
                  </li>
                ))}
              </ul>
            </div>
          )}

          <div className="sticky bottom-0 z-10 -mx-6 mb-4 border-t border-gray-200 bg-white px-4 py-3 sm:static sm:mx-0 sm:border-0 sm:bg-transparent sm:px-0 sm:py-0">
            <ListingActions home={home} onApply={onApply} onGetPrice={onGetPrice} />
          </div>

          {/* Action Buttons */}
          <div className="mb-4 flex flex-col gap-3 sm:flex-row">
            {hasTour && (
              <button
                type="button"
                aria-pressed={showTour}
                className={`flex-1 inline-flex items-center justify-center gap-2 rounded-lg py-3.5 text-sm font-semibold transition ${showTour ? 'bg-blue-600 text-white' : 'border-2 border-blue-600 bg-white text-blue-700 hover:bg-blue-50'}`}
                onClick={() => {
                  setShowFloorplan(false);
                  if (!showTour) onToggleTour();
                }}
              >
                <Box size={18} aria-hidden="true" /> Watch 3D tour
              </button>
            )}
            <button
              className="flex-1 inline-flex items-center justify-center gap-2 py-3.5 rounded-lg font-semibold text-sm bg-blue-600 text-white hover:bg-blue-700 transition"
              onClick={() => {
                onClose();
                onAskTex(`Tell me more about the ${home.model_name}. What are its key features, pricing, and availability?`);
              }}
            >
              <MessageCircle size={18} /> Ask Tex About This Home
            </button>
            <button
              className="flex-1 inline-flex items-center justify-center gap-2 py-3.5 rounded-lg font-semibold text-sm bg-emerald-500 text-white hover:bg-emerald-600 transition"
              onClick={isOrderableFloorplan ? onGetPrice : onScheduleTour}
            >
              {isOrderableFloorplan ? (
                <><Home size={18} /> Discuss Build Options</>
              ) : (
                <><Calendar size={18} /> Schedule a Tour</>
              )}
            </button>
            <button
              type="button"
              onClick={onGetPrice}
              className="flex-1 inline-flex items-center justify-center gap-2 rounded-lg bg-[var(--cp-accent)] py-3.5 text-sm font-semibold text-[var(--cp-bg)] transition hover:bg-[var(--cp-accent-hot)]"
            >
              <DollarSign size={18} /> Check Price & Availability
            </button>
          </div>

          <div className="flex gap-3 mb-4 flex-col sm:flex-row">
            <a
              href={`tel:${BUSINESS_PHONE_RAW}`}
              className="flex-1 inline-flex items-center justify-center gap-2 py-2.5 rounded-lg text-sm font-medium bg-white text-slate-600 border-2 border-gray-200 hover:border-emerald-500 hover:text-emerald-500 transition no-underline"
            >
              <Phone size={16} /> Call {BUSINESS_PHONE}
            </a>
            {onCreateAd && (
              <button
                className="flex-1 inline-flex items-center justify-center gap-2 py-2.5 rounded-lg text-sm font-medium bg-white text-slate-600 border-2 border-gray-200 hover:border-violet-500 hover:text-violet-500 transition"
                onClick={() => {
                  onClose();
                  onCreateAd(home.model_name);
                }}
              >
                <Video size={16} /> Create Ad
              </button>
            )}
          </div>

          {/* Location */}
          <div className="flex flex-wrap items-center gap-2 px-3 py-2.5 rounded-lg bg-slate-50 text-sm text-gray-500">
            <MapPin size={14} />
            <span>{BUSINESS_FULL_ADDRESS} — {BUSINESS_HOURS}</span>
            <a
              href={`https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(BUSINESS_FULL_ADDRESS)}`}
              target="_blank"
              rel="noreferrer"
              className="inline-flex items-center gap-1 font-medium text-blue-600 hover:text-blue-800 hover:underline no-underline"
            >
              <MapPin size={14} /> Get directions
            </a>
          </div>

          {/* Similar Homes */}
          <SimilarHomes
            currentHome={home}
            allHomes={allHomes}
            onSelectHome={(newHome) => {
              onSelectSimilar(newHome);
              onSetPhotoIndex(0);
            }}
          />
        </div>
      </div>
    </div>
  );
}

// ─── Similar Homes Component ───
function SimilarHomes({ currentHome, allHomes, onSelectHome }) {
  if (!currentHome || !allHomes?.length) return null;

  const currentSpecs = currentHome.specs || {};

  // Calculate similarity score
  const scored = allHomes
    .filter(h => h.id !== currentHome.id)
    .map(h => {
      const specs = h.specs || {};
      let score = 0;

      // Same manufacturer
      if (h.manufacturer === currentHome.manufacturer) score += 3;

      // Same classification
      if (h.classification === currentHome.classification) score += 2;

      // Similar beds
      const bedDiff = Math.abs((specs.beds || 0) - (currentSpecs.beds || 0));
      if (bedDiff === 0) score += 3;
      else if (bedDiff === 1) score += 1;

      // Similar baths
      const bathDiff = Math.abs((specs.baths || 0) - (currentSpecs.baths || 0));
      if (bathDiff === 0) score += 2;
      else if (bathDiff <= 0.5) score += 1;

      // Similar sqft (within 200)
      const sqftDiff = Math.abs((specs.sq_ft || 0) - (currentSpecs.sq_ft || 0));
      if (sqftDiff <= 200) score += 2;
      else if (sqftDiff <= 400) score += 1;

      // Similar price range
      const priceA = currentHome.price_value || 0;
      const priceB = h.price_value || 0;
      if (priceA && priceB) {
        const priceDiff = Math.abs(priceA - priceB) / priceA;
        if (priceDiff <= 0.1) score += 2;
        else if (priceDiff <= 0.2) score += 1;
      }

      return { home: h, score };
    })
    .filter(item => item.score >= 4) // Only show if reasonably similar
    .sort((a, b) => b.score - a.score)
    .slice(0, 3);

  if (scored.length === 0) return null;

  return (
    <div className="mt-6 pt-6 border-t border-gray-200">
      <h3 className="flex items-center gap-2 text-base font-semibold text-slate-800 mb-4">
        <Box size={16} aria-hidden="true" /> Similar Homes
      </h3>
      <div className="grid gap-3"
           style={{ gridTemplateColumns: 'repeat(auto-fill, minmax(200px, 1fr))' }}>
        {scored.map(({ home }) => {
          const image = getHomeImage(home);
          const imageIsPlan = cardImageIsFloorplan(home);
          const href = listingPath(home);
          const className = 'flex flex-col p-3 bg-slate-50 border-2 border-transparent rounded-xl text-left transition hover:border-blue-500 hover:bg-white hover:shadow-md no-underline';
          const body = (
            <>
              <div className="h-[100px] rounded-lg overflow-hidden bg-slate-200 flex items-center justify-center mb-3">
                <SinglePhoto
                  url={image}
                  alt={listingImageAlt(home, image, 1, 1, { floorplan: imageIsPlan })}
                  className={imageIsPlan ? 'h-full w-full object-contain bg-white' : 'h-full w-full object-cover'}
                  imgProps={{
                    sizes: getImageSizes('similar-homes'),
                    loading: 'lazy',
                    decoding: 'async',
                  }}
                  fallback={<Home size={24} className="text-gray-300" />}
                />
              </div>
              <div className="font-semibold text-slate-800 text-sm leading-tight mb-1">
                {home.model_name}
              </div>
              <div className="text-xs text-gray-500 mb-1">
                {home.specs?.beds}BR · {home.specs?.baths}BA · {home.specs?.sq_ft?.toLocaleString()} sqft
              </div>
              <div className="font-bold text-green-900 text-sm">
                <PublicPrice home={home} linkPhone={false} />
              </div>
            </>
          );
          if (href) {
            return (
              <a key={home.id} href={href} className={className}>
                {body}
              </a>
            );
          }
          return (
            <button key={home.id} type="button" className={className} onClick={() => onSelectHome(home)}>
              {body}
            </button>
          );
        })}
      </div>
    </div>
  );
}


// ─── Lead Capture Form Modal ───
export function LeadCaptureForm({ home, type, onClose, onBookAppointment, onSubmitted }) {
  const [formData, setFormData] = useState({ name: '', phone: '', email: '', message: '' });
  const [submitting, setSubmitting] = useState(false);
  const [submitted, setSubmitted] = useState(false);
  const [error, setError] = useState('');
  const [persistedLeadId, setPersistedLeadId] = useState('');
  const modalRef = useRef(null);
  useFocusTrap(modalRef);
  const normalizedEmail = normalizeOptionalEmail(formData.email);

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (!formData.name || !formData.phone) {
      setError('Name and phone number are required.');
      return;
    }
    if (formData.phone.replace(/\D/g, '').length < 10) {
      setError('Please enter a valid 10-digit phone number.');
      return;
    }
    setSubmitting(true);
    setError('');
    const intent = type === 'tour' ? 'tour' : type === 'apply' ? 'apply' : 'quote';
    const requestLabel = type === 'tour'
      ? 'Tour Request'
      : type === 'apply'
        ? 'Financing Inquiry'
        : 'Price Quote Request';
    try {
      const resp = await fetch('/api/contact', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          name: formData.name,
          phone: formData.phone,
          ...(normalizedEmail ? { email: normalizedEmail } : {}),
          home_id: getHomeIdentifier(home),
          home_model: home.model_name,
          // Shown to staff in the new-lead email ("Interested in: ...").
          home_stock: stockId(home) || undefined,
          home_url: listingPath(home) || undefined,
          message: `${requestLabel} — ${home.model_name}. ${formData.message}`.trim(),
          source: `inventory_${intent}`,
          ...getUtmParams(),
          ...getJourneyAttribution(),
        }),
      });
      // Validation/storage issues can return either non-2xx or {success:false},
      // so gate the success path on BOTH HTTP and response payload.
      const result = await resp.json().catch(() => ({}));
      if (!resp.ok || !result.success) {
        setError(safeUserMessage(extractErrorMessage(result), `Something went wrong. Please call us at ${BUSINESS_PHONE}.`));
        return;
      }
      setPersistedLeadId(result.lead_id || '');
      await prepareEnhancedConversion?.(normalizedEmail);
      trackEvent('lead_captured', { home: home.model_name, home_id: getHomeIdentifier(home), type: intent });
      armThankYouConversion?.();
      if (onSubmitted) {
        onSubmitted({
          name: formData.name,
          phone: formData.phone,
          ...(normalizedEmail ? { email: normalizedEmail } : {}),
          notes: `Interested in ${home.model_name}.${formData.message.trim() ? ` ${formData.message.trim()}` : ''}`,
          leadId: result.lead_id || '',
          source: `inventory_${intent}_handoff`,
          home: home.model_name,
          homeId: getHomeIdentifier(home),
          intent,
        });
        return;
      }
      setSubmitted(true);
    } catch {
      setError(`Something went wrong. Please call us at ${BUSINESS_PHONE}.`);
    } finally {
      setSubmitting(false);
    }
  };

  const handleBookAppointment = () => {
    const intent = type === 'tour' ? 'tour' : type === 'apply' ? 'apply' : 'quote';
    const details = formData.message.trim();
    trackEvent('appointment_handoff_started', {
      source: `inventory_${intent}_handoff`,
      home: home.model_name,
      home_id: getHomeIdentifier(home),
      intent,
    });
    onBookAppointment?.({
      name: formData.name,
      phone: formData.phone,
      ...(normalizedEmail ? { email: normalizedEmail } : {}),
      notes: `Interested in ${home.model_name}.${details ? ` ${details}` : ''}`,
      leadId: persistedLeadId,
      source: `inventory_${intent}_handoff`,
      home: home.model_name,
      homeId: getHomeIdentifier(home),
      intent,
    });
  };

  return (
    <div
      className="fixed inset-0 z-[110] flex items-end justify-center bg-black/75 p-0 sm:items-center sm:p-4"
      onClick={onClose}
    >
      <div
        ref={modalRef}
        className="relative max-h-[100dvh] w-full max-w-md overflow-y-auto rounded-t-2xl bg-white p-6 sm:rounded-2xl"
        onClick={e => e.stopPropagation()}
      >
        <button
          onClick={onClose}
          aria-label="Close"
          className="absolute top-3 right-3 w-8 h-8 rounded-full text-gray-700 hover:bg-slate-100 hover:text-gray-900 flex items-center justify-center transition"
        >
          <X size={20} />
        </button>

        {submitted ? (
          <AppointmentHandoffCard
            title="Thank You!"
            description={`We received your ${type === 'tour' ? 'tour request' : type === 'apply' ? 'question about financing' : 'price quote request'} for the ${home.model_name}. Reserve a showroom time now or keep browsing.`}
            onStart={handleBookAppointment}
            onContinue={onClose}
          />
        ) : (
          <>
            <div className="text-center mb-6">
              <h3 className="text-xl font-bold text-slate-800 mb-2">
                {type === 'tour' ? 'Schedule a Tour' : type === 'apply' ? 'Ask about Financing' : 'Get a Price Quote'}
              </h3>
              <p className="text-sm text-gray-500">
                {type === 'tour' ? 'Visit' : type === 'apply' ? 'Ask about financing for' : 'Get pricing for'} the <strong>{home.model_name}</strong>
                {home.specs?.beds && ` — ${home.specs.beds} Bed, ${home.specs.baths} Bath`}
                {home.specs?.sq_ft && `, ${home.specs.sq_ft.toLocaleString()} sqft`}
              </p>
            </div>

            <form onSubmit={handleSubmit} className="flex flex-col gap-4">
              <div className="flex flex-col gap-1.5">
                <label htmlFor="lead-name" className="text-sm font-medium text-gray-700">Name *</label>
                <input
                  id="lead-name"
                  className="px-3 py-2.5 rounded-lg border-2 border-gray-200 text-sm focus:border-blue-500 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--cp-accent)] transition"
                  type="text"
                  autoComplete="name"
                  value={formData.name}
                  onChange={e => setFormData(f => ({ ...f, name: e.target.value }))}
                  placeholder="Your full name"
                  required
                />
              </div>
              <div className="flex flex-col gap-1.5">
                <label htmlFor="lead-phone" className="text-sm font-medium text-gray-700">Phone *</label>
                <input
                  id="lead-phone"
                  className="px-3 py-2.5 rounded-lg border-2 border-gray-200 text-sm focus:border-blue-500 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--cp-accent)] transition"
                  type="tel"
                  autoComplete="tel"
                  value={formData.phone}
                  onChange={e => setFormData(f => ({ ...f, phone: e.target.value }))}
                  placeholder="(281) 000-0000"
                  required
                />
              </div>
              <div className="flex flex-col gap-1.5">
                <label htmlFor="lead-email" className="text-sm font-medium text-gray-700">Email</label>
                <input
                  id="lead-email"
                  className="px-3 py-2.5 rounded-lg border-2 border-gray-200 text-sm focus:border-blue-500 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--cp-accent)] transition"
                  type="text"
                  inputMode="email"
                  autoComplete="email"
                  value={formData.email}
                  onChange={e => setFormData(f => ({ ...f, email: e.target.value }))}
                  placeholder="you@email.com"
                />
              </div>
              <div className="flex flex-col gap-1.5">
                <label htmlFor="lead-details" className="text-sm font-medium text-gray-700">
                  {type === 'tour' ? 'Preferred date/time' : 'Additional details'}
                </label>
                <textarea
                  id="lead-details"
                  className="px-3 py-2.5 rounded-lg border-2 border-gray-200 text-sm focus:border-blue-500 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--cp-accent)] transition"
                  value={formData.message}
                  onChange={e => setFormData(f => ({ ...f, message: e.target.value }))}
                  placeholder={type === 'tour' ? 'e.g., Saturday morning, weekday after 5pm...' : 'Any questions or preferences...'}
                  rows={3}
                />
              </div>

              {error && (
                <div role="alert" className="flex items-center gap-2 text-sm text-red-700 bg-red-50 px-3 py-2 rounded-lg">
                  <AlertCircle size={14} /> {error}
                </div>
              )}

              <button
                type="submit"
                disabled={submitting}
                className="btn-primary w-full inline-flex items-center justify-center gap-2 disabled:opacity-60 disabled:cursor-not-allowed"
              >
                {submitting ? (
                  <><Loader2 size={16} className="animate-spin" /> Submitting...</>
                ) : type === 'tour' ? (
                  <><Calendar size={16} /> Request Tour</>
                ) : type === 'apply' ? (
                  <><DollarSign size={16} /> Send Financing Question</>
                ) : (
                  <><DollarSign size={16} /> Get Quote</>
                )}
              </button>
            </form>
          </>
        )}
      </div>
    </div>
  );
}
