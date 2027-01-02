import { GlassCard } from '@/components/liquid-glass/glass-card';
import { GlassButton } from '@/components/liquid-glass/glass-button';
import { GlassInput } from '@/components/liquid-glass/glass-input';
import { Switch } from '@/components/liquid-glass/controls/Switch';
import { RangeSlider } from '@/components/liquid-glass/controls/RangeSlider';
import type { ReactNode } from 'react';

/* 玻璃卡片：外面这层 .panel 是底色兜底（WebGL 不可用或还在首帧时也读得清），
   里面 GlassCard 画真正的折射/磨砂玻璃。 */
export function Card({
  icon,
  title,
  tail,
  children,
  className = '',
}: {
  icon?: ReactNode;
  title?: ReactNode;
  tail?: ReactNode;
  children?: ReactNode;
  className?: string;
}) {
  return (
    <div className={`panel ${className}`}>
      <GlassCard surface="frosted" className="block w-full px-5 py-4">
        {title !== undefined && (
          <div className="card-h">
            {icon && <span className="ic">{icon}</span>}
            <span>{title}</span>
            {tail && <span className="tail">{tail}</span>}
          </div>
        )}
        {children}
      </GlassCard>
    </div>
  );
}

/** 标题下面那段灰字 */
export function Hint({ children, className = '' }: { children: ReactNode; className?: string }) {
  return <p className={`hint ${className}`}>{children}</p>;
}

export function Btn({
  children,
  onClick,
  icon,
  size = 'sm',
  className = '',
  disabled,
  tone = 'plain',
  type = 'button',
  title,
}: {
  children?: ReactNode;
  onClick?: () => void;
  icon?: ReactNode;
  size?: 'sm' | 'md' | 'lg';
  className?: string;
  disabled?: boolean;
  tone?: 'plain' | 'primary' | 'danger' | 'quiet';
  title?: string;
  type?: 'button' | 'submit';
}) {
  const look =
    tone === 'primary'
      ? 'text-white [&_svg]:text-white'
      : tone === 'danger'
        ? 'text-rose-500 dark:text-rose-300'
        : tone === 'quiet'
          ? 'opacity-70'
          : '';
  return (
    <GlassButton
      size={size}
      icon={icon}
      onClick={onClick}
      type={type}
      disabled={disabled}
      className={`${look} ${className}`}
      style={
        tone === 'primary'
          ? { background: 'linear-gradient(135deg,#2f6bff,#8b5cf6)', borderColor: 'transparent' }
          : undefined
      }
    >
      {children}
    </GlassButton>
  );
}

export function Field({
  label,
  children,
  className = '',
}: {
  label: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  return (
    <label className={`field ${className}`}>
      <span>{label}</span>
      {children}
    </label>
  );
}

export function TextInput({
  value,
  onChange,
  placeholder,
  type = 'text',
  size = 'md',
  className = '',
  start,
  end,
  autoComplete,
  onEnter,
  autoFocus,
  onBlur,
  readOnly,
}: {
  value: string;
  onChange: (v: string) => void;
  placeholder?: string;
  type?: string;
  size?: 'sm' | 'md' | 'lg';
  className?: string;
  start?: ReactNode;
  end?: ReactNode;
  autoComplete?: string;
  onEnter?: () => void;
  onBlur?: () => void;
  autoFocus?: boolean;
  readOnly?: boolean;
}) {
  return (
    <GlassInput
      size={size}
      type={type}
      value={value}
      start={start}
      end={end}
      autoComplete={autoComplete}
      autoFocus={autoFocus}
      readOnly={readOnly}
      clearable={!readOnly}
      clearLabel="清掉"
      placeholder={placeholder}
      className={`w-full ${className}`}
      onChange={(e: any) => onChange(e?.target?.value ?? '')}
      onBlur={onBlur}
      onKeyDown={(e: any) => {
        if (e.key === 'Enter' && onEnter) {
          e.preventDefault();
          onEnter();
        }
      }}
    />
  );
}

export function Toggle({
  checked,
  onChange,
  label,
}: {
  checked: boolean;
  onChange: (v: boolean) => void;
  label: string;
}) {
  return <Switch checked={checked} onChange={onChange} label={label} size="md" labelSide="right" />;
}

export function Slider({
  value,
  onChange,
  min,
  max,
  step = 1,
  label,
  color,
}: {
  value: number;
  onChange: (v: number) => void;
  min: number;
  max: number;
  step?: number;
  label: string;
  color?: string;
}) {
  return (
    <RangeSlider
      value={value}
      onChange={onChange}
      min={min}
      max={max}
      step={step}
      label={label}
      size="md"
      color={color}
      showValue={false}
    />
  );
}

/** 数字滑条旁边那颗会跟着走的胶囊 */
export function Readout({ children }: { children: ReactNode }) {
  return <span className="pill">{children}</span>;
}
