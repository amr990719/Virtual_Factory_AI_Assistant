using System;
using UnityEngine;
using UnityEngine.InputSystem;

namespace Factory.App
{
    /// <summary>The selected asset. It can be chosen on the floor, in the list or in the graph.</summary>
    public sealed class SelectionController : MonoBehaviour
    {
        const float ClickPixels = 6;

        CameraRig _rig;
        FactoryFloor _floor;
        Vector2 _pressed;
        bool _pressing;

        public event Action<string> Changed;

        /// <summary>An asset ID, or null.</summary>
        public string Selected { get; private set; }

        public void Initialise(CameraRig rig, FactoryFloor floor)
        {
            _rig = rig;
            _floor = floor;
        }

        public void Select(string assetId)
        {
            if (assetId != null && _floor.Machine(assetId) == null)
                assetId = null;
            _floor.Select(assetId);
            if (assetId == Selected)
                return;
            Selected = assetId;
            Changed?.Invoke(assetId);
        }

        /// <summary>Select it and move the camera there.</summary>
        public void Focus(string assetId)
        {
            Select(assetId);
            if (_floor.Machine(assetId) is not { } machine)
                return;
            // A conveyor is long, so keep more of it in view.
            _rig.LookAt(machine.transform.position, machine is ConveyorView ? 17 : 9);
        }

        void Update()
        {
            var mouse = Mouse.current;
            if (mouse == null || _rig == null)
                return;
            var position = mouse.position.ReadValue();
            if (mouse.leftButton.wasPressedThisFrame)
            {
                _pressing = !_rig.IsOverInterface(position);
                _pressed = position;
            }
            if (!mouse.leftButton.wasReleasedThisFrame || !_pressing)
                return;
            _pressing = false;
            if (Vector2.Distance(position, _pressed) <= ClickPixels)
                Select(AssetAt(position));
        }

        /// <summary>The asset at a screen position, or null.</summary>
        public string AssetAt(Vector2 screen)
        {
            var ray = _rig.Camera.ScreenPointToRay(screen);
            return Physics.Raycast(ray, out var hit, 200)
                ? hit.collider.GetComponentInParent<MachineView>()?.AssetId
                : null;
        }
    }
}
