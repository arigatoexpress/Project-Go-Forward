import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import StaffHome from '../pages/StaffHome';

describe('StaffHome', () => {
  afterEach(() => {
    cleanup();
  });

  it('renders all 4 primary task buttons and navigates to each destination', () => {
    const onNavigate = vi.fn();
    render(<StaffHome onNavigate={onNavigate} />);

    fireEvent.click(screen.getByRole('button', { name: /Answer a lead/i }));
    fireEvent.click(screen.getByRole('button', { name: /Add or change a home/i }));
    fireEvent.click(screen.getByRole('button', { name: /^Add Photos/ }));
    fireEvent.click(screen.getByRole('button', { name: /Documents/i }));

    expect(onNavigate).toHaveBeenNthCalledWith(1, 'crm');
    expect(onNavigate).toHaveBeenNthCalledWith(2, 'manage-inventory');
    expect(onNavigate).toHaveBeenNthCalledWith(3, 'photos');
    expect(onNavigate).toHaveBeenNthCalledWith(4, 'documents');
  });

  it('shows the plain-English cheat sheet without engineering jargon', () => {
    const { container } = render(<StaffHome onNavigate={vi.fn()} />);

    expect(screen.getByRole('heading', { name: /Quick Step-by-Step Cheat Sheet/i })).toBeInTheDocument();
    expect(container.textContent).toContain('www.texashomeoutlet.com/staff');
    expect(container.textContent).toContain('Call for Price');
    expect(container.textContent).toContain('never spends money');
    expect(container.textContent).toContain('You cannot break the public website from these screens');

    for (const jargon of ['Cloud Run', 'Firestore', 'GCS', 'API', 'repository', 'kubectl']) {
      expect(container.textContent).not.toContain(jargon);
    }
  });
});
