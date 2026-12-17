import { describe, expect, it, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import RegisterForm from './RegisterForm';

const registerMock = vi.fn();
vi.mock('../context/AuthContext', () => ({ useAuth: () => ({ register: registerMock }) }));
vi.mock('../utils/toast', () => ({ toastError: vi.fn(), toastSuccess: vi.fn() }));

const fill = (label, value) => fireEvent.change(screen.getByLabelText(label), { target: { value } });

const setup = () =>
  render(
    <MemoryRouter>
      <RegisterForm />
    </MemoryRouter>,
  );

describe('RegisterForm', () => {
  beforeEach(() => registerMock.mockReset());

  it('marks names optional, shows the password hint and what is missing', () => {
    setup();
    expect(screen.getAllByText('(אופציונלי)')).toHaveLength(2);
    expect(screen.getByText(/לפחות 8 תווים/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'הרשמה' })).toBeDisabled();
    expect(screen.getByText(/כדי להמשיך חסר:.*אימייל תקין/)).toBeInTheDocument();
  });

  it('toggles password visibility with an accessible button', () => {
    setup();
    const pw = screen.getByLabelText('סיסמה');
    expect(pw).toHaveAttribute('type', 'password');
    fireEvent.click(screen.getAllByRole('button', { name: 'הצג סיסמה' })[0]);
    expect(pw).toHaveAttribute('type', 'text');
    expect(screen.getAllByRole('button', { name: 'הסתר סיסמה' }).length).toBeGreaterThan(0);
  });

  it('flags a short password with aria-invalid and an alert banner, without calling the API', async () => {
    setup();
    fill(/אימייל/, 'a@b.co');
    fill(/מספר טלפון/, '0501234567');
    fill('סיסמה', 'abc12');
    fill('אימות סיסמה', 'abc12');
    fireEvent.click(screen.getByLabelText(/קראתי ואני מסכים/));
    fireEvent.click(screen.getByRole('button', { name: 'הרשמה' }));
    await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent('לפחות 8 תווים'));
    const pw = screen.getByLabelText('סיסמה');
    expect(pw).toHaveAttribute('aria-invalid', 'true');
    expect(pw.getAttribute('aria-describedby')).toContain('register-password-error');
    expect(registerMock).not.toHaveBeenCalled();
  });
});
