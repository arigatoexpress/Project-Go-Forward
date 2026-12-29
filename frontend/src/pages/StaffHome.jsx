import React from 'react';
import { Camera, ClipboardList, FileText, Users } from 'lucide-react';

const TASKS = [
  { key: 'crm', label: 'Answer a lead', hint: 'Call or write someone who asked about a home', icon: Users },
  { key: 'manage-inventory', label: 'Add or change a home', hint: 'Set the price and add photos of the real home', icon: ClipboardList },
  { key: 'photos', label: 'Add Photos', hint: 'Put lot photos on several homes', icon: Camera },
  { key: 'documents', label: 'Documents', hint: 'Fill and share paperwork', icon: FileText },
];

const QUICK_STEPS = [
  {
    title: '1. Bookmark one address',
    body: 'Save www.texashomeoutlet.com/staff on your phone or office computer. Type your work email and tap Email me a sign-in link. You stay signed in — tap Sign out only on a shared desk.',
  },
  {
    title: '2. When a customer asks about a home (Answer a lead)',
    body: 'Call or email them back first, then tap Log first contact once so everyone on the team knows they were helped.',
  },
  {
    title: '3. Putting a price on a home (Add or change a home)',
    body: 'Only type a dollar price after Lee or the owner approves it, then press Save. Leaving the price box blank automatically shows Call for Price.',
  },
  {
    title: '4. Adding lot pictures (Add Photos)',
    body: 'Use real photos taken on our lot — never a floor plan or an internet picture. Wait for the green saved message before closing the page.',
  },
  {
    title: '5. Paperwork & Ad Studio safety',
    body: 'Documents helps prepare customer paperwork packets. In Ad Studio, pressing Generate Script or Prepare Draft never posts to social media and never spends money. Google Ads stays turned off.',
  },
];

export default function StaffHome({ onNavigate }) {
  return (
    <div className="max-w-3xl mx-auto px-4 py-8 text-[var(--cp-text)]">
      <h1 className="text-3xl font-bold mb-2">Staff Home</h1>
      <p className="text-lg text-[var(--cp-muted)] mb-8 leading-relaxed">
        Pick one job. The two at the top are the ones you will use most: answer a person, or add a home with real photos.
      </p>
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
        {TASKS.map((task) => {
          const Icon = task.icon;
          return (
            <button
              key={task.key}
              type="button"
              onClick={() => onNavigate(task.key)}
              className="flex items-start gap-4 rounded-2xl border border-[var(--cp-border)] bg-[var(--cp-panel)] p-6 text-left shadow-sm hover:border-[var(--cp-accent)] hover:bg-[var(--cp-surface)] min-h-32"
            >
              <span className="rounded-xl bg-[var(--cp-accent-dim)] p-3 text-[var(--cp-accent)]">
                <Icon size={28} aria-hidden="true" />
              </span>
              <span>
                <span className="block text-xl font-semibold">{task.label}</span>
                <span className="block mt-1 text-base text-[var(--cp-muted)] leading-relaxed">{task.hint}</span>
              </span>
            </button>
          );
        })}
      </div>

      <section
        aria-labelledby="quick-cheat-sheet-heading"
        className="mt-10 rounded-2xl border border-[var(--cp-border)] bg-[var(--cp-panel)] p-6 sm:p-8 shadow-sm"
      >
        <h2 id="quick-cheat-sheet-heading" className="text-2xl font-bold mb-2">
          Quick Step-by-Step Cheat Sheet (No Tech Skills Needed)
        </h2>
        <p className="text-base text-[var(--cp-muted)] mb-6 leading-relaxed">
          Plain-English reminders for everyday work. Take your time — every change asks before anything goes to a customer.
        </p>
        <ol className="space-y-5">
          {QUICK_STEPS.map((step) => (
            <li
              key={step.title}
              className="rounded-xl border border-[var(--cp-border)] bg-[var(--cp-surface)] p-4 sm:p-5"
            >
              <h3 className="text-lg font-semibold mb-1">{step.title}</h3>
              <p className="text-base text-[var(--cp-muted)] leading-relaxed">{step.body}</p>
            </li>
          ))}
        </ol>
        <p className="mt-6 rounded-xl border border-[var(--cp-border)] bg-[var(--cp-surface)] p-4 text-base text-[var(--cp-text)] leading-relaxed">
          <strong>Good news:</strong> You cannot break the public website from these screens. If anything looks wrong, take a photo or screenshot of the screen and send it to Lee or Ari.
        </p>
      </section>
    </div>
  );
}
