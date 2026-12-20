using System;
using UnityEngine;
using UnityEngine.InputSystem;

namespace Factory.App
{
    /// <summary>
    /// Orbit with the right mouse button, pan with the middle one (or the arrow keys, or WASD),
    /// zoom with the wheel. Uses wall-clock time, so it works while the factory is paused.
    /// </summary>
    [RequireComponent(typeof(Camera))]
    public sealed class CameraRig : MonoBehaviour
    {
        const float DegreesPerPixel = 0.22f;
        const float KeyMetresPerS = 14;
        const float Nearest = 4;
        const float Farthest = 70;
        const float Lowest = 8;
        const float Highest = 88;
        const float SmoothingS = 0.09f;

        [SerializeField] float overviewPitch = 42;

        Vector3 _target;
        float _distance;
        float _yaw;
        float _pitch;
        Vector3 _shownTarget;
        float _shownDistance;
        bool _dragging;
        bool _overview; // until the user looks at something else
        Rect _bounds = new(-6, -1, 45, 15);

        /// <summary>The floor the target may move over.</summary>
        public Rect Bounds
        {
            get => _bounds;
            set
            {
                _bounds = value;
                if (_overview)
                    ShowOverview();
            }
        }

        /// <summary>Says whether the interface is at this screen position, which then gets the input.</summary>
        public Func<Vector2, bool> IsOverInterface { get; set; } = _ => false;

        /// <summary>Says whether keys go to a text field.</summary>
        public Func<bool> IsTyping { get; set; } = () => false;

        public Camera Camera { get; private set; }
        public Vector3 Target => _target;
        public float Distance => _distance;

        void Awake()
        {
            Camera = GetComponent<Camera>();
            ShowOverview();
            _shownTarget = _target;
            _shownDistance = _distance;
            Place();
        }

        public void ShowOverview()
        {
            _pitch = overviewPitch;
            _yaw = 0;
            _target = new Vector3(_bounds.center.x, 0, _bounds.center.y);
            _overview = true;
            FitOverview();
        }

        /// <summary>As near as possible with the whole floor in view, whatever the window's shape.</summary>
        void FitOverview()
        {
            const float margin = 1.04f;
            const float highest = 3.8f; // the gantry
            var inverse = Quaternion.Inverse(Quaternion.Euler(_pitch, _yaw, 0));
            var up = Mathf.Tan(Camera.fieldOfView * Mathf.Deg2Rad / 2);
            var right = up * Camera.aspect;
            var distance = Nearest;
            for (var corner = 0; corner < 8; corner++)
            {
                var point = new Vector3(
                    (corner & 1) == 0 ? _bounds.xMin : _bounds.xMax,
                    (corner & 2) == 0 ? 0 : highest,
                    (corner & 4) == 0 ? _bounds.yMin : _bounds.yMax);
                var seen = inverse * (point - _target);
                distance = Mathf.Max(distance, margin * Mathf.Max(
                    Mathf.Abs(seen.x) / right, Mathf.Abs(seen.y) / up) - seen.z);
            }
            _distance = Mathf.Min(distance, Farthest);
        }

        public void LookAt(Vector3 point, float distance = 9)
        {
            _overview = false;
            _target = Limit(new Vector3(point.x, 0.8f, point.z));
            _distance = Mathf.Clamp(distance, Nearest, Farthest);
        }

        void LateUpdate()
        {
            ReadMouse(Mouse.current);
            ReadKeyboard(Keyboard.current);
            if (_overview)
                FitOverview(); // the space between the panels may have changed
            var blend = 1 - Mathf.Exp(-Time.unscaledDeltaTime / SmoothingS);
            _shownTarget = Vector3.Lerp(_shownTarget, _target, blend);
            _shownDistance = Mathf.Lerp(_shownDistance, _distance, blend);
            Place();
        }

        void ReadMouse(Mouse mouse)
        {
            if (mouse == null)
                return;
            var free = !IsOverInterface(mouse.position.ReadValue());
            var orbit = mouse.rightButton;
            var pan = mouse.middleButton;
            if (orbit.wasPressedThisFrame || pan.wasPressedThisFrame)
                _dragging = free; // a drag that began on the interface stays there
            if (_dragging && orbit.isPressed)
                Orbit(mouse.delta.ReadValue());
            else if (_dragging && pan.isPressed)
                Pan(mouse.delta.ReadValue());
            var wheel = mouse.scroll.ReadValue().y;
            if (free && wheel != 0)
                Zoom(Math.Sign(wheel));
        }

        void ReadKeyboard(Keyboard keyboard)
        {
            if (keyboard == null || IsTyping())
                return;
            var x = Axis(keyboard.dKey.isPressed || keyboard.rightArrowKey.isPressed,
                keyboard.aKey.isPressed || keyboard.leftArrowKey.isPressed);
            var z = Axis(keyboard.wKey.isPressed || keyboard.upArrowKey.isPressed,
                keyboard.sKey.isPressed || keyboard.downArrowKey.isPressed);
            if (x != 0 || z != 0)
                Move(new Vector2(x, z) * (KeyMetresPerS * Time.unscaledDeltaTime));
            if (keyboard.homeKey.wasPressedThisFrame)
                ShowOverview();
        }

        static int Axis(bool positive, bool negative) => (positive ? 1 : 0) - (negative ? 1 : 0);

        internal void Orbit(Vector2 pixels)
        {
            _overview = false;
            _yaw += pixels.x * DegreesPerPixel;
            _pitch = Mathf.Clamp(_pitch - pixels.y * DegreesPerPixel, Lowest, Highest);
        }

        internal void Pan(Vector2 pixels) =>
            Move(-pixels * (_distance * Mathf.Tan(Camera.fieldOfView * Mathf.Deg2Rad / 2) * 2
                            / Mathf.Max(1, Camera.pixelHeight)));

        internal void Zoom(int steps)
        {
            _overview = false;
            _distance = Mathf.Clamp(_distance * Mathf.Pow(0.88f, steps), Nearest, Farthest);
        }

        void Move(Vector2 metres)
        {
            _overview = false;
            var heading = Quaternion.Euler(0, _yaw, 0);
            _target = Limit(_target + heading * new Vector3(metres.x, 0, metres.y));
        }

        Vector3 Limit(Vector3 point) => new(
            Mathf.Clamp(point.x, Bounds.xMin, Bounds.xMax), point.y,
            Mathf.Clamp(point.z, Bounds.yMin, Bounds.yMax));

        void Place()
        {
            var rotation = Quaternion.Euler(_pitch, _yaw, 0);
            transform.SetPositionAndRotation(
                _shownTarget - rotation * Vector3.forward * _shownDistance, rotation);
        }
    }
}
