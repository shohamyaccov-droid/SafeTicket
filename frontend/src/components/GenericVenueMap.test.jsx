import { describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import GenericVenueMap from './GenericVenueMap';
import { GENERIC_VENUES } from '../utils/genericVenueMaps';

const hangar = GENERIC_VENUES.find((v) => v.key === 'hangar-11');

describe('GenericVenueMap', () => {
  it('renders every zone as a button and the stage', () => {
    render(<GenericVenueMap venue={hangar} />);
    expect(screen.getAllByRole('button').length).toBeGreaterThanOrEqual(2);
    expect(screen.getByText('במה')).toBeInTheDocument();
    expect(screen.getByRole('group', { name: /האנגר 11/ })).toBeInTheDocument();
  });

  it('shows a price pin for zones on sale and reports clicks', () => {
    const onZoneClick = vi.fn();
    render(
      <GenericVenueMap
        venue={hangar}
        onZoneClick={onZoneClick}
        sectionMapStatus={{ 'hg-1': { status: 'available', minPrice: 250 } }}
      />,
    );
    expect(screen.getAllByTestId('generic-price-pin')).toHaveLength(1);
    fireEvent.click(screen.getByRole('button', { name: /אולם/ }));
    expect(onZoneClick).toHaveBeenCalledWith('hg-1');
  });

  it('renders nothing without a venue', () => {
    const { container } = render(<GenericVenueMap venue={null} />);
    expect(container).toBeEmptyDOMElement();
  });
});
