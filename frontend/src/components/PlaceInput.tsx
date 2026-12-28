import { useEffect, useId, useRef, useState } from 'react';
import { searchPlaces, type Place } from '../api';

interface Props {
  label: string;
  placeholder: string;
  place: Place | null;
  onChange: (place: Place | null) => void;
}

const SEARCH_DELAY_MS = 280;
const MIN_LENGTH = 3;

/** Text field with place suggestions. Follows the ARIA combobox pattern. */
export function PlaceInput({ label, placeholder, place, onChange }: Props) {
  const id = useId();
  const [text, setText] = useState(place?.label ?? '');
  const [suggestions, setSuggestions] = useState<Place[]>([]);
  const [status, setStatus] = useState('');
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const typing = useRef(false);

  // The parent can set the place too (sample trips, swap button).
  useEffect(() => {
    if (place) {
      typing.current = false;
      setText(place.label);
      setOpen(false);
    }
  }, [place]);

  useEffect(() => {
    const query = text.trim();
    if (!typing.current || query.length < MIN_LENGTH) {
      setSuggestions([]);
      setStatus('');
      return;
    }
    const controller = new AbortController();
    const timer = setTimeout(async () => {
      setStatus('Searching…');
      try {
        const { places, cities_only } = await searchPlaces(query, controller.signal);
        setSuggestions(places);
        setActive(0);
        if (places.length) setStatus('');
        else if (cities_only) setStatus('Address search is down. Enter a city, such as "Omaha, NE".');
        else setStatus('No place found in the US, Canada or Mexico.');
      } catch (error) {
        if (!controller.signal.aborted) {
          setSuggestions([]);
          setStatus((error as Error).message);
        }
      }
    }, SEARCH_DELAY_MS);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [text]);

  const choose = (choice: Place) => {
    typing.current = false;
    setText(choice.label);
    setOpen(false);
    onChange(choice);
  };

  const onKeyDown = (event: React.KeyboardEvent) => {
    if (event.key === 'Escape') setOpen(false);
    if (!open || !suggestions.length) return;
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault();
      const step = event.key === 'ArrowDown' ? 1 : -1;
      setActive((active + step + suggestions.length) % suggestions.length);
    } else if (event.key === 'Enter') {
      event.preventDefault();
      choose(suggestions[active]);
    }
  };

  const expanded = open && suggestions.length > 0;
  return (
    <div className="field place">
      <label htmlFor={id}>{label}</label>
      <input
        id={id}
        type="text"
        role="combobox"
        autoComplete="off"
        maxLength={120}
        placeholder={placeholder}
        value={text}
        aria-expanded={expanded}
        aria-controls={`${id}-list`}
        aria-activedescendant={expanded ? `${id}-${active}` : undefined}
        aria-autocomplete="list"
        onChange={(event) => {
          typing.current = true;
          setText(event.target.value);
          setOpen(true);
          if (place) onChange(null);
        }}
        onFocus={() => setOpen(true)}
        onBlur={() => {
          setOpen(false);
          // Leaving the field with suggestions on screen takes the highlighted one.
          if (!place && typing.current && suggestions.length) choose(suggestions[active]);
        }}
        onKeyDown={onKeyDown}
      />
      {expanded && (
        <ul id={`${id}-list`} role="listbox" aria-label={`${label} suggestions`}>
          {suggestions.map((suggestion, index) => (
            <li
              key={suggestion.label}
              id={`${id}-${index}`}
              role="option"
              aria-selected={index === active}
              // mousedown runs before the input's blur
              onMouseDown={(event) => {
                event.preventDefault();
                choose(suggestion);
              }}
              onMouseEnter={() => setActive(index)}
            >
              {suggestion.label}
            </li>
          ))}
        </ul>
      )}
      {open && status && (
        <p className="hint" role="status">
          {status}
        </p>
      )}
    </div>
  );
}
